// Draws the ASCII look live in the browser, so people see it before they wait.
// It mirrors app/converter.py and app/photo.py: change them together.
const Preview = (() => {
  const CELLS = { chunky: [10, 20], normal: [7, 14], fine: [5, 10] };
  const STANDARD = " .`'-,:;~_^\"!/=+*<>i?lcrtjvxzsunoeaJLCYXTZUOQ0dbpqkhmwMWB8&%$#@";
  const LONG_SIDE = 854, FPS = 15, LOOP = 10, OVERSAMPLE = 3;
  const canvas = document.getElementById("preview");
  const screen = canvas.getContext("2d");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const make = (w, h) => {
    const c = Object.assign(document.createElement("canvas"), { width: w, height: h });
    const g = c.getContext("2d", { willReadFrequently: true });
    g.imageSmoothingQuality = "high";
    return g;
  };

  let options = { look: "mono", detail: "normal", chars: "", motion: "zoom" };
  let source = null; // { kind: "demo" | "photo" | "video", element, width, height }
  let atlas, grid, small, sharp, sharpPixels, still, frame, rain, noise;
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
    return { masks: list.map((glyph) => glyph.mask), lookup, shade };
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

  function tick(now) {
    requestAnimationFrame(tick);
    if (!playing || !source || document.hidden || now - last < 1000 / FPS - 4) return;
    if (calm.matches && last && !paint.stale) return;
    last = now;
    paint.stale = false;
    paint(calm.matches ? 0.5 : ((now - began) / 1000 / LOOP) % 1);
  }

  function show(next) {
    source = next;
    began = performance.now();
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
      if (changes.motion && changes.motion !== options.motion) began = performance.now();
      options = { ...options, ...changes };
      rebuild();
      paint.stale = true;
    },
    play(on) { playing = on; },
  };
})();
