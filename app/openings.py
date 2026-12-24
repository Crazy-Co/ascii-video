"""Openings: characters fly around for a few seconds, then form the picture."""

from __future__ import annotations

from typing import Callable, Iterator

import numpy as np
from PIL import Image, ImageDraw

from .converter import Atlas, ConversionError, _font, pick, undrawable

SECONDS = {"swirl": 3.5, "bang": 3.5, "birds": 4.0, "name": 4.5}
MAX_MESSAGE = 30


def clean_message(text: str) -> str:
    """Validate the words for the "name" opening."""
    text = " ".join(text.split())
    if not text:
        raise ConversionError("Type a name or short message for the opening.")
    if len(text) > MAX_MESSAGE:
        raise ConversionError(f"Keep the message to {MAX_MESSAGE} characters or fewer.")
    if bad := undrawable(text.replace(" ", "")):
        raise ConversionError(
            f"We can't draw this in the message: {' '.join(bad)}  Stick to letters, numbers and symbols."
        )
    return text


def smooth(value, start, end) -> np.ndarray:
    """0 before start, 1 after end, easing in between."""
    x = np.clip((value - start) / (end - start), 0, 1)
    return x * x * (3 - 2 * x)


def write_message(text: str, width: int, height: int, cell: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """Text drawn as large as it fits: its shape, and (x, y) positions that fill it."""
    words, best = text.split(), (0, [text])
    for limit in range(1, len(text) + 1):
        lines: list[str] = []
        for word in words:
            if lines and len(lines[-1]) + 1 + len(word) <= limit:
                lines[-1] += " " + word
            else:
                lines.append(word)
        longest = max(map(len, lines))
        size = int(min(width * 0.9 / (longest * 0.6), height * 0.8 / (len(lines) * 1.15)))
        best = max(best, (size, lines), key=lambda option: option[0])
    size, lines = best
    mask = Image.new("L", (width, height))
    pen, font = ImageDraw.Draw(mask), _font(max(size, 1))
    for number, line in enumerate(lines):
        middle = height / 2 + (number - (len(lines) - 1) / 2) * size * 1.15
        # 0.36 em puts capital letters in the middle of their line.
        pen.text((width / 2, middle + size * 0.36), line, fill=255, font=font, anchor="ms")
    y, x = np.mgrid[0:height:cell[1] * 0.4, 0:width:cell[0] * 0.7].reshape(2, -1)
    shape = np.asarray(mask) > 128
    inside = shape[y.astype(int), x.astype(int)]
    return shape, np.stack([x[inside], y[inside]], axis=1)


def opening(
    kind: str, pixels: np.ndarray, atlas: Atlas, look: str, count: int,
    swap: np.ndarray | None = None, message: str = "",
) -> Iterator[np.ndarray]:
    """count frames that end on the picture in pixels.

    app/static/preview.js draws the same openings in the browser. Change both together.
    """
    rows, cols, _ = pixels.shape
    _, cell_h, cell_w = atlas.glyphs.shape
    height, width = rows * cell_h, cols * cell_w
    random = np.random.default_rng(11)
    n = rows * cols
    a, b, c, d = random.random((4, n))

    index, shade = pick(pixels, atlas, look, swap)
    index = index.ravel()
    shade = shade.reshape(n, -1).astype(np.float32) / 256
    # Dark areas have no characters of their own, so lend them some for the ride.
    empty = shade.max(axis=1) < 0.25
    index = np.where(empty, 1 + (a * (len(atlas.chars) - 1)).astype(int), index)
    flying = np.maximum(shade, 0.22 + 0.3 * b[:, None])

    y, x = np.mgrid[0:rows, 0:cols]
    home_x, home_y = (x.ravel() + 0.5) * cell_w, (y.ravel() + 0.5) * cell_h
    mid_x, mid_y = width / 2, height / 2
    half = np.hypot(mid_x, mid_y)  # from the center to a corner
    reach = np.hypot(home_x - mid_x, home_y - mid_y) / half
    angle = np.arctan2(home_y - mid_y, home_x - mid_x)

    # Each opening says where every character is at time p (0 to 1), how far it has
    # settled into the picture (0 to 1), and how white-hot it glows (0 to 1).
    Places = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]

    def swirl(p: float) -> Places:
        """Everything circles the middle on rings, slowing as it falls into place."""
        gap = 1.7 * cell_h / half
        ring = (np.floor(reach / gap) + 0.5 + 0.45 * (a - 0.5)) * gap
        stop = 0.7 + 0.22 * reach + 0.05 * b
        left = np.clip(1 - p / stop, 0, 1) ** 1.4
        # Rings wider than the screen are only partly full, so spread those out evenly.
        spread = 0.3 + 6 * smooth(reach * half / min(mid_x, mid_y), 0.85, 1.25)
        turned = angle + spread * (d - 0.5) + 2 * np.pi * (1.1 + 1.3 * (1 - reach)) * left
        settle = smooth(p, stop - 0.24, stop)
        return mid_x + ring * half * np.cos(turned), mid_y + ring * half * np.sin(turned), settle, 0 * a

    def bang(p: float) -> Places:
        """A trembling spark bursts, then gravity pulls the pieces into place."""
        burst = np.clip((p - 0.16) / 0.42, 0, 1)
        speed = np.where(b < 0.25, 0.95 + 0.1 * a, 0.15 + 0.8 * c)  # a quarter form a shock ring
        spark = 0.035 * np.sqrt(c) * (0.4 + p / 0.16 * 0.6) * (1 + 0.15 * np.sin(90 * p))
        away = (spark + speed * (1 - (1 - burst) ** 3)) * half
        turned = angle + 1.2 * (d - 0.5) + 0.5 * burst
        land = 0.48 + 0.22 * reach + 0.06 * a
        heat = np.full(n, 1 - smooth(p, 0.18, 0.45))
        return mid_x + away * np.cos(turned), mid_y + away * np.sin(turned), smooth(p, land, land + 0.2), heat

    def birds(p: float) -> Places:
        """A flock wheels across the sky, then lands from left to right."""
        wide = np.sqrt(-2 * np.log(1 - 0.98 * a))  # thick in the middle, thin at the edges
        one, two, three = wide * np.cos(2 * np.pi * d), wide * np.sin(2 * np.pi * d), 2.4 * (b + c - 1)
        near = one * np.cos(5 * p) + three * np.sin(5 * p)
        late = p - 0.045 * near  # those behind follow a moment later
        path = 2 * np.pi * late
        flock_x = 0.5 + 0.24 * np.sin(1.5 * path - 1) - 1.1 * (1 - smooth(late, -0.12, 0.16))
        flock_y = 0.48 + 0.17 * np.sin(2.2 * path + 0.4)
        body = 1 + 0.35 * np.sin(9 * p)
        px = (flock_x + 0.13 * near * body) * width
        py = (flock_y + 0.07 * two / body + 0.1 * np.sin(2.2 * near + 12 * p) * body) * height
        land = 0.5 + 0.22 * home_x / width + 0.06 * b
        return px, py, smooth(p, land, land + 0.2), 0 * a

    def name(p: float) -> Places:
        """Characters gather into words, hold, then scatter into the picture."""
        gather = smooth(p, 0.1 * b, 0.12 + 0.1 * b)
        blast = 1 - (1 - np.clip((p - 0.6) / 0.3, 0, 1)) ** 2
        px = home_x + (word_x - home_x) * gather + 0.3 * half * blast * np.cos(2 * np.pi * d) * (0.3 + a)
        py = home_y + (word_y - home_y) * gather + 0.3 * half * blast * np.sin(2 * np.pi * d) * (0.3 + a)
        land = 0.64 + 0.12 * a
        heat = np.where(spare, 0, gather * (1 - smooth(p, 0.6, 0.75)))
        return px, py, smooth(p, land, land + 0.2), heat

    spare = np.zeros(n, dtype=bool)  # hidden until the words break apart
    if kind == "name":
        shape, spots = write_message(message, width, height, (cell_w, cell_h))
        spots = random.permutation(spots)
        order = random.permutation(n)
        spots = spots[:n] if len(spots) else np.array([[mid_x, mid_y]])
        word_x, word_y = spots[order % len(spots)].T
        spare = order >= len(spots)
    places: Callable[[float], Places] = {
        "swirl": swirl, "bang": bang, "birds": birds, "name": name
    }[kind]

    # Every inked pixel of every character, so that they can overlap while moving.
    inked = [np.nonzero(glyph > 40) for glyph in atlas.glyphs]
    sizes = np.array([len(rows_) for rows_, _ in inked])
    starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    ink_y, ink_x = (np.concatenate([part[k] for part in inked]) for k in (0, 1))
    ink = np.concatenate([g[at] for g, at in zip(atlas.glyphs, inked)]).astype(np.float32)

    def spell(index: np.ndarray) -> tuple[np.ndarray, ...]:
        """For each inked pixel: whose it is, where it sits in the cell, how strong."""
        owner = np.repeat(np.arange(n), sizes[index])
        first = np.cumsum(sizes[index]) - sizes[index]
        sample = np.arange(len(owner)) - first[owner] + starts[index][owner]
        return owner, ink_x[sample], ink_y[sample], ink[sample]

    own = spell(index)
    # Words read best in the heaviest characters.
    heavy = len(atlas.chars) - 1 - (a * min(12, len(atlas.chars) - 1)).astype(int)
    bold = spell(np.where(spare, 0, heavy)) if kind == "name" else own

    def draw(frame: np.ndarray, p: float, brightness: float) -> None:
        px, py, settle, heat = places(p)
        owner, off_x, off_y, strength = bold if kind == "name" and p < 0.6 else own
        left = np.rint(px + (home_x - px) * settle - cell_w / 2).astype(int)[owner] + off_x
        top = np.rint(py + (home_y - py) * settle - cell_h / 2).astype(int)[owner] + off_y
        seen = (left >= 0) & (left < width) & (top >= 0) & (top < height)
        if kind == "name" and 0.24 <= p < 0.6:  # trim the letters to a clean edge
            seen[seen] = shape[top[seen], left[seen]]
        fade = smooth(p, 0, 0.06) if kind != "birds" else 1
        glow = flying + (1 - flying) * heat[:, None]
        glow = np.where(spare, smooth(p, 0.6, 0.7), 1)[:, None] * glow * fade
        level = (glow + (shade - glow) * settle[:, None]) * brightness
        value = level[owner[seen]] * strength[seen, None]
        frame[top[seen], left[seen]] = value

    for number in range(count):
        p = number / count
        frame = np.zeros((height, width, shade.shape[1]), dtype=np.uint8)
        draw(frame, max(p - 0.5 / count, 0), 0.4)  # a faint trail
        draw(frame, p, 1)
        yield frame if look == "color" else frame[:, :, 0]
