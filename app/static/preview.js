// Draws the ASCII look live in the browser, so people see it before they wait.
// It mirrors app/converter.py, app/photo.py and app/openings.py: change them together.
const Preview = (() => {
  const CELLS = { chunky: [10, 20], normal: [7, 14], fine: [5, 10] };
  const STANDARD = " .`'-,:;~_^\"!/=+*<>i?lcrtjvxzsunoeaJLCYXTZUOQ0dbpqkhmwMWB8&%$#@";
  const LONG_SIDE = 854, FPS = 15, LOOP = 10, INTROS = { swirl: 3.5, bang: 3.5, birds: 4, name: 4.5 }, OVERSAMPLE = 3;
  const canvas = document.getElementById("preview");
  const screen = canvas.getContext("2d");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const make = (w, h) => {
    const c = Object.assign(document.createElement("canvas"), { width: w, height: h });
    const g = c.getContext("2d", { willReadFrequently: true });
    g.imageSmoothingQuality = "high";
    return g;
  };

  let options = { look: "mono", detail: "normal", chars: "", motion: "zoom", opening: "none", message: "" };
  let source = null; // { kind: "demo" | "photo" | "video", element, width, height }
  let atlas, grid, small, sharp, sharpPixels, still, frame, rain, noise, riders;
  let began = 0, last = 0, playing = true;

  function buildAtlas(chars, [w, h]) {
    const g = make(w, h);
    g.font = `700 ${Math.round(w / 0.6)}px "JetBrains Mono", monospace`;
    g.textBaseline = "alphabetic";
    g.fillStyle = "#fff";
    const size = Math.round(w / 0.6);
    const baseline = (h - 1.32 * size) / 2 + 1.02 * size; // JetBrains Mono's metrics
    const list = [...new Set(" " + (chars.replace(/\s/g, "") || STANDARD))].map((char) => {
      g.clearRect(0, 0, w, h);
      g.fillText(char, 0, baseline);
      const data = g.getImageData(0, 0, w, h).data;
      const mask = new Uint8Array(w * h);
      let ink = 0;
      for (let i = 0; i < mask.length; i++) ink += mask[i] = data[i * 4 + 3];
      return { mask, ink };
    }).sort((a, b) => a.ink - b.ink);
    const most = list.at(-1).ink || 1;
    const lookup = new Uint8Array(256), shade = new Float32Array(256);
    for (let level = 0; level < 256; level++) {
      const tone = level < 8 ? 0 : (level / 255) ** 1.1;
      let i = list.findIndex((glyph) => glyph.ink / most >= tone * 0.98);
      if (i < 0) i = list.length - 1;
      lookup[level] = i;
      shade[level] = Math.min(1, tone / Math.max(list[i].ink / most, 0.01));
    }
    const masks = list.map((glyph) => glyph.mask);
    // Just the inked pixels, for characters that fly around in the opening.
    const inked = masks.map((mask) => Uint16Array.from(mask.keys()).filter((i) => mask[i] > 40));
    return { masks, inked, lookup, shade };
  }

  function stretchContrast(g, w, h) {
    const image = g.getImageData(0, 0, w, h), d = image.data, counts = new Uint32Array(256);
    for (let i = 0; i < d.length; i += 4) counts[(d[i] * 77 + d[i + 1] * 150 + d[i + 2] * 29) >> 8]++;
    const edge = w * h * 0.005;
    let low = 0, high = 255;
    for (let sum = counts[0]; sum <= edge && low < 254;) sum += counts[++low];
    for (let sum = counts[255]; sum <= edge && high > low + 1;) sum += counts[--high];
    const scale = 255 / (high - low);
    for (let i = 0; i < d.length; i += 4) for (let c = 0; c < 3; c++) d[i + c] = (d[i + c] - low) * scale;
    g.putImageData(image, 0, 0);
  }

  function rebuild() {
    if (!source) return;
    const cell = CELLS[options.detail], scale = LONG_SIDE / Math.max(source.width, source.height);
    const cols = Math.max(1, Math.round(source.width * scale / cell[0]));
    const rows = Math.max(1, Math.round(source.height * scale / cell[1]));
    grid = { cols, rows, w: cell[0], h: cell[1] };
    atlas = buildAtlas(options.chars, cell);
    small = make(cols, rows);
    canvas.width = cols * cell[0];
    canvas.height = rows * cell[1];
    frame = screen.createImageData(canvas.width, canvas.height);
    noise = Float32Array.from({ length: cols * rows }, Math.random);
    rain = Array.from({ length: cols }, () => [2 + Math.floor(Math.random() * 4), Math.random()]);
    riders = makeRiders();
    if (source.kind === "photo") {
      const w = cols * OVERSAMPLE, h = rows * OVERSAMPLE;
      sharp = make(w, h);
      // Halve in steps: browsers skip pixels when shrinking a big photo in one go.
      let from = source.element, fw = source.width, fh = source.height;
      while (fw > w * 2 && fh > h * 2) {
        fw = Math.round(fw / 2); fh = Math.round(fh / 2);
        const half = make(fw, fh);
        half.drawImage(from, 0, 0, fw, fh);
        from = half.canvas;
      }
      sharp.fillRect(0, 0, w, h); // see-through photos get a black background
      sharp.drawImage(from, 0, 0, w, h);
      stretchContrast(sharp, w, h);
      sharpPixels = sharp.getImageData(0, 0, w, h).data;
      small.drawImage(sharp.canvas, 0, 0, cols, rows);
      still = small.getImageData(0, 0, cols, rows).data;
    }
  }

  // Shaded balls drifting around: shown until someone picks a file.
  function drawDemo(t) {
    const { cols, rows } = grid, turn = 2 * Math.PI * t, unit = cols / 100;
    small.setTransform(1, 0, 0, 1, 0, 0);
    small.fillStyle = "#04050a";
    small.fillRect(0, 0, cols, rows);
    small.setTransform(unit, 0, 0, unit * grid.w / grid.h, 0, 0);
    const balls = [
      [34 + 14 * Math.sin(turn), 29 + 6 * Math.cos(turn * 2), 21, "255,122,72"],
      [70 + 9 * Math.cos(turn), 22 + 7 * Math.sin(turn * 2 + 1), 14, "86,150,255"],
      [62 - 20 * Math.sin(turn + .6), 45 + 5 * Math.cos(turn), 8, "255,222,90"],
    ];
    for (const [x, y, r, color] of balls) {
      const light = small.createRadialGradient(x - r * .4, y - r * .45, r * .05, x, y, r);
      light.addColorStop(0, "#fff");
      light.addColorStop(.25, `rgb(${color})`);
      light.addColorStop(.8, `rgb(${color.split(",").map((c) => Math.round(c * .3))})`);
      light.addColorStop(1, `rgb(${color.split(",").map((c) => Math.round(c * .08))})`);
      small.fillStyle = light;
      small.beginPath();
      small.arc(x, y, r, 0, 7);
      small.fill();
    }
    small.setTransform(1, 0, 0, 1, 0, 0);
  }

  // Returns the colors for each cell, plus an optional character override.
  function cellsAt(t) {
    const { cols, rows } = grid, any = () => 1 + Math.floor(Math.random() * (atlas.masks.length - 1));
    const read = () => small.getImageData(0, 0, cols, rows).data;
    if (source.kind === "demo") { drawDemo(t); return [read()]; }
    if (source.kind === "video") { small.drawImage(source.element, 0, 0, cols, rows); return [read()]; }

    const turn = 2 * Math.PI * t, w = cols * OVERSAMPLE, h = rows * OVERSAMPLE;
    if (options.motion === "zoom") {
      const s = 1 / (1 + 0.2 * (1 - Math.cos(turn)));
      small.drawImage(sharp.canvas, (1 - s) * (0.5 + 0.25 * Math.sin(turn)) * w, (1 - s) * 0.45 * h, s * w, s * h, 0, 0, cols, rows);
      return [read()];
    }
    const out = new Uint8ClampedArray(cols * rows * 4), swap = new Int16Array(cols * rows).fill(-1);
    for (let y = 0, n = 0; y < rows; y++) {
      const down = (y + 0.5) / rows;
      for (let x = 0; x < cols; x++, n++) {
        const across = (x + 0.5) / cols, at = n * 4;
        let r = still[at], g = still[at + 1], b = still[at + 2];
        if (options.motion === "wave") {
          const u = 0.5 + (across - 0.5) * 0.94 + 0.022 * Math.sin(2 * Math.PI * (down * 2 - t * 3));
          const v = 0.5 + (down - 0.5) * 0.94 + 0.022 * Math.sin(2 * Math.PI * (across * 1.5 + t * 2));
          const p = (Math.floor(v * h) * w + Math.floor(u * w)) * 4;
          r = sharpPixels[p]; g = sharpPixels[p + 1]; b = sharpPixels[p + 2];
        } else if (options.motion === "type") {
          const typed = Math.min(t / 0.4, (1 - t) / 0.12) * 1.15 - (down * 0.75 + across * 0.05 + noise[n] * 0.2);
          if (typed <= 0) r = g = b = 0;
          else if (typed < 0.12) { r = Math.max(r, 150); g = Math.max(g, 150); b = Math.max(b, 150); swap[n] = any(); }
        } else {
          const behind = ((t * rain[x][0] + rain[x][1]) % 1) * 1.5 - down;
          const glow = behind >= 0 ? Math.exp(-behind * 4.5) : 0, head = behind >= 0 && behind < 1.5 / rows;
          const gain = 0.55 + 0.9 * glow, lift = 45 * glow;
          [r, g, b] = head ? [235, 235, 235] : [r * gain + lift, g * gain + lift, b * gain + lift];
          if (head || (glow > 0.25 && Math.random() < 0.06)) swap[n] = any();
        }
        out[at] = r; out[at + 1] = g; out[at + 2] = b;
      }
    }
    return [out, swap];
  }

  function paint(t) {
    const [cells, swap] = cellsAt(t), { cols, rows, w, h } = grid, out = frame.data, stride = canvas.width * 4;
    const color = options.look === "color";
    for (let y = 0, n = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++, n++) {
        const at = n * 4, red = cells[at], green = cells[at + 1], blue = cells[at + 2];
        const gray = (red * 77 + green * 150 + blue * 29) >> 8, swapped = swap && swap[n] >= 0;
        const mask = atlas.masks[swapped ? swap[n] : atlas.lookup[gray]];
        const shade = swapped ? gray / 255 : atlas.shade[gray], peak = Math.max(red, green, blue, 1);
        const r = color ? shade * red / peak : shade, g = color ? shade * green / peak : shade, b = color ? shade * blue / peak : shade;
        for (let j = 0, m = 0; j < h; j++) {
          let p = (y * h + j) * stride + x * w * 4;
          for (let i = 0; i < w; i++, m++, p += 4) {
            out[p] = mask[m] * r; out[p + 1] = mask[m] * g; out[p + 2] = mask[m] * b; out[p + 3] = 255;
          }
        }
      }
    }
    screen.putImageData(frame, 0, 0);
  }

  // --- openings: characters fly around, then form the picture ---

  function smooth(value, start, end) {
    const x = Math.min(Math.max((value - start) / (end - start), 0), 1);
    return x * x * (3 - 2 * x);
  }

  function shuffle(list) {
    for (let i = list.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [list[i], list[j]] = [list[j], list[i]];
    }
    return list;
  }

  // The words drawn as large as they fit: their shape, and spots that fill it.
  function writeMessage(text, width, height) {
    text = text.trim().replace(/\s+/g, " ") || "Your name";
    let best = { size: 0, lines: [text] };
    for (let limit = 1; limit <= text.length; limit++) {
      const lines = [];
      for (const word of text.split(" ")) {
        if (lines.length && lines.at(-1).length + 1 + word.length <= limit) lines[lines.length - 1] += " " + word;
        else lines.push(word);
      }
      const longest = Math.max(...lines.map((line) => line.length));
      const size = Math.floor(Math.min(width * 0.9 / (longest * 0.6), height * 0.8 / (lines.length * 1.15)));
      if (size > best.size) best = { size, lines };
    }
    const g = make(width, height);
    g.font = `700 ${best.size}px "JetBrains Mono", monospace`;
    g.textAlign = "center";
    best.lines.forEach((line, i) => {
      g.fillText(line, width / 2, height / 2 + (i - (best.lines.length - 1) / 2) * best.size * 1.15 + best.size * 0.36);
    });
    const data = g.getImageData(0, 0, width, height).data, spots = [];
    const shape = Uint8Array.from({ length: width * height }, (_, i) => data[i * 4 + 3] > 128);
    for (let y = 0; y < height; y += grid.h * 0.4) {
      for (let x = 0; x < width; x += grid.w * 0.7) if (shape[Math.floor(y) * width + Math.floor(x)]) spots.push([x, y]);
    }
    return { shape, spots: shuffle(spots) };
  }

  function makeRiders() {
    const { cols, rows, w, h } = grid, midX = canvas.width / 2, midY = canvas.height / 2, half = Math.hypot(midX, midY);
    const count = cols * rows, top = atlas.masks.length - 1, gap = 1.7 * h / half;
    const words = options.opening === "name" ? writeMessage(options.message, canvas.width, canvas.height) : { spots: [] };
    const order = shuffle(Array.from({ length: count }, (_, i) => i)), spots = words.spots.slice(0, count);
    if (!spots.length) spots.push([midX, midY]);
    const list = Array.from({ length: count }, (_, n) => {
      const [a, b, c, d] = [Math.random(), Math.random(), Math.random(), Math.random()];
      const homeX = (n % cols + 0.5) * w, homeY = (Math.floor(n / cols) + 0.5) * h;
      const reach = Math.hypot(homeX - midX, homeY - midY) / half, wide = Math.sqrt(-2 * Math.log(1 - 0.98 * a));
      const [wordX, wordY] = spots[order[n] % spots.length];
      return {
        a, b, c, d, homeX, homeY, reach, wordX, wordY,
        angle: Math.atan2(homeY - midY, homeX - midX),
        dim: 0.22 + 0.3 * b,
        ring: (Math.floor(reach / gap) + 0.5 + 0.45 * (a - 0.5)) * gap,
        spread: 0.3 + 6 * smooth(reach * half / Math.min(midX, midY), 0.85, 1.25),
        one: wide * Math.cos(2 * Math.PI * d), two: wide * Math.sin(2 * Math.PI * d), three: 2.4 * (b + c - 1),
        spare: options.opening === "name" && order[n] >= spots.length,
        heavy: top - Math.floor(a * Math.min(12, top)),
      };
    });
    return { list, shape: words.shape, midX, midY, half };
  }

  // Where a character is at time p (0 to 1), how settled it is, and how white-hot.
  const paths = {
    swirl(o, p, { midX, midY, half }) {
      const stop = 0.7 + 0.22 * o.reach + 0.05 * o.b, left = Math.min(Math.max(1 - p / stop, 0), 1) ** 1.4;
      const turned = o.angle + o.spread * (o.d - 0.5) + 2 * Math.PI * (1.1 + 1.3 * (1 - o.reach)) * left;
      return [midX + o.ring * half * Math.cos(turned), midY + o.ring * half * Math.sin(turned), smooth(p, stop - 0.24, stop), 0];
    },
    bang(o, p, { midX, midY, half }) {
      const burst = Math.min(Math.max((p - 0.16) / 0.42, 0), 1);
      const speed = o.b < 0.25 ? 0.95 + 0.1 * o.a : 0.15 + 0.8 * o.c;
      const spark = 0.035 * Math.sqrt(o.c) * (0.4 + p / 0.16 * 0.6) * (1 + 0.15 * Math.sin(90 * p));
      const away = (spark + speed * (1 - (1 - burst) ** 3)) * half, turned = o.angle + 1.2 * (o.d - 0.5) + 0.5 * burst;
      const land = 0.48 + 0.22 * o.reach + 0.06 * o.a;
      return [midX + away * Math.cos(turned), midY + away * Math.sin(turned), smooth(p, land, land + 0.2), 1 - smooth(p, 0.18, 0.45)];
    },
    birds(o, p, { midX, midY }) {
      const near = o.one * Math.cos(5 * p) + o.three * Math.sin(5 * p), late = p - 0.045 * near, path = 2 * Math.PI * late;
      const flockX = 0.5 + 0.24 * Math.sin(1.5 * path - 1) - 1.1 * (1 - smooth(late, -0.12, 0.16));
      const flockY = 0.48 + 0.17 * Math.sin(2.2 * path + 0.4), body = 1 + 0.35 * Math.sin(9 * p);
      const land = 0.5 + 0.22 * o.homeX / (2 * midX) + 0.06 * o.b;
      return [
        (flockX + 0.13 * near * body) * 2 * midX,
        (flockY + 0.07 * o.two / body + 0.1 * Math.sin(2.2 * near + 12 * p) * body) * 2 * midY,
        smooth(p, land, land + 0.2), 0,
      ];
    },
    name(o, p, { half }) {
      const gather = smooth(p, 0.1 * o.b, 0.12 + 0.1 * o.b);
      const blast = (1 - (1 - Math.min(Math.max((p - 0.6) / 0.3, 0), 1)) ** 2) * 0.3 * half * (0.3 + o.a);
      const land = 0.64 + 0.12 * o.a;
      return [
        o.homeX + (o.wordX - o.homeX) * gather + blast * Math.cos(2 * Math.PI * o.d),
        o.homeY + (o.wordY - o.homeY) * gather + blast * Math.sin(2 * Math.PI * o.d),
        smooth(p, land, land + 0.2), o.spare ? 0 : gather * (1 - smooth(p, 0.6, 0.75)),
      ];
    },
  };

  function paintOpening(p) {
    const [cells, swap] = cellsAt(0), { w, h } = grid, out = frame.data, kind = options.opening;
    const width = canvas.width, height = canvas.height, color = options.look === "color";
    for (let i = 0; i < out.length; i += 4) { out[i] = out[i + 1] = out[i + 2] = 0; out[i + 3] = 255; }
    for (const [time, brightness] of [[Math.max(p - 0.5 / (INTROS[kind] * FPS), 0), 0.4], [p, 1]]) {
      const words = kind === "name" && time < 0.6, trim = words && time >= 0.24;
      const fade = kind === "birds" ? 1 : smooth(time, 0, 0.06), hidden = smooth(time, 0.6, 0.7);
      riders.list.forEach((o, n) => {
        if (words && o.spare) return;
        const red = cells[n * 4], green = cells[n * 4 + 1], blue = cells[n * 4 + 2];
        const gray = (red * 77 + green * 150 + blue * 29) >> 8, swapped = swap && swap[n] >= 0;
        const peak = Math.max(red, green, blue, 1), shade = swapped ? gray / 255 : atlas.shade[gray];
        let glyph = swapped ? swap[n] : atlas.lookup[gray];
        if (shade < 0.25) glyph = 1 + Math.floor(o.a * (atlas.masks.length - 1));
        if (words) glyph = o.heavy;

        const [x, y, settle, heat] = paths[kind](o, time, riders);
        const left = Math.round(x + (o.homeX - x) * settle - w / 2), up = Math.round(y + (o.homeY - y) * settle - h / 2);
        if (left <= -w || up <= -h || left >= width || up >= height) return;

        const level = (part) => {
          const own = color ? shade * part / peak : shade, flying = Math.max(own, o.dim);
          const glow = (flying + (1 - flying) * heat) * fade * (o.spare ? hidden : 1);
          return brightness * (glow + (own - glow) * settle);
        };
        const r = level(red), g = level(green), b = level(blue), mask = atlas.masks[glyph];
        for (const i of atlas.inked[glyph]) {
          const px = left + i % w, py = up + Math.floor(i / w);
          if (px < 0 || py < 0 || px >= width || py >= height) continue;
          if (trim && !riders.shape[py * width + px]) continue;
          const at = (py * width + px) * 4;
          out[at] = mask[i] * r; out[at + 1] = mask[i] * g; out[at + 2] = mask[i] * b;
        }
      });
    }
    screen.putImageData(frame, 0, 0);
  }

  function restart() {
    began = performance.now();
    if (source?.kind === "video") { source.element.pause(); source.element.currentTime = 0; }
  }

  function tick(now) {
    requestAnimationFrame(tick);
    if (!playing || !source || document.hidden || now - last < 1000 / FPS - 4) return;
    if (calm.matches && last && !paint.stale) return;
    last = now;
    paint.stale = false;
    if (calm.matches) return paint(0.5);
    const intro = INTROS[options.opening] ?? 0, video = source.kind === "video" && source.element;
    let seconds = (now - began) / 1000;
    if (video ? video.ended : seconds >= LOOP) { restart(); seconds = 0; }
    if (seconds < intro) return paintOpening(Math.max(seconds, 0) / intro);
    if (video && video.paused && !video.ended) video.play().catch(() => {});
    paint(Math.min((seconds - intro) / (LOOP - intro), 1));
  }

  function show(next) {
    source = next;
    restart();
    rebuild();
    paint.stale = true;
  }

  document.fonts.load('700 12px "JetBrains Mono"').catch(() => {}).then(() => {
    rebuild();
    paint.stale = true;
    requestAnimationFrame(tick);
  });

  return {
    demo: () => show({ kind: "demo", width: 16, height: 9 }),
    photo: (element) => show({ kind: "photo", element, width: element.naturalWidth, height: element.naturalHeight }),
    video: (element) => show({ kind: "video", element, width: element.videoWidth, height: element.videoHeight }),
    set(changes) {
      if (changes.motion !== options.motion || changes.opening !== options.opening || changes.message !== options.message) restart();
      options = { ...options, ...changes };
      rebuild();
      paint.stale = true;
    },
    play(on) {
      playing = on;
      if (!on && source?.kind === "video") source.element.pause();
    },
  };
})();
