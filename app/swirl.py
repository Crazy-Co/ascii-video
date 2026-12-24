"""The opening: characters crash in as a wave, whirl around, then form the picture."""

from __future__ import annotations

from typing import Iterator

import numpy as np

from .converter import Atlas, pick

SECONDS = 3.5


def smooth(value: np.ndarray | float, start, end) -> np.ndarray:
    """0 before start, 1 after end, easing in between."""
    x = np.clip((value - start) / (end - start), 0, 1)
    return x * x * (3 - 2 * x)


def opening(
    pixels: np.ndarray, atlas: Atlas, look: str, count: int, swap: np.ndarray | None = None
) -> Iterator[np.ndarray]:
    """count frames that end on the picture in pixels.

    app/static/preview.js draws the same opening in the browser. Change both together.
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
    home_x, home_y = (x.ravel() + 0.5) / cols, (y.ravel() + 0.5) / rows
    from_x, from_y = home_x - 0.5, home_y - 0.5
    reach = np.hypot(from_x, from_y) / 0.7071
    ring = 0.12 + 0.88 * (0.75 * reach + 0.25 * c)
    angle = np.arctan2(from_y, from_x) + 0.5 * (d - 0.5)
    angle = angle + 0.3 * np.sin(3 * angle - 9 * ring)  # gathers into three arms

    # The wave: a body of flowing lines behind a hollow face, and a lip curling over.
    lip = b < 0.24
    far = 1.3 * c**1.3
    line = (np.floor(d * 16) + 0.45 * a) / 16
    crest = 0.14
    surface = 0.8 - (0.8 - crest) * np.exp(-((far / 0.55) ** 2))
    along = b / 0.24  # 0 where the lip leaves the crest, 1 at its tip
    bend = along * 1.35 * np.pi - np.pi / 2
    curl = (0.2 - 0.1 * along) * (1 - 0.5 * (1 - along) * (np.floor(d * 5) + 0.4 * a) / 5)
    land = 0.52 + 0.28 * (0.7 * reach + 0.3 * a)  # when each one leaves for home

    def places(p: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        front = -0.25 + p / 0.3
        ripple = 0.018 * np.sin(12 * far + 26 * p + 5 * line)
        wave_x = np.where(
            lip, front + curl * np.cos(bend) * height / width,
            front - far - 0.2 * np.sin(np.pi * line) * np.exp(-3 * far),
        )
        wave_y = np.where(
            lip, crest + 0.2 + curl * np.sin(bend), surface + (1.03 - surface) * line + ripple
        )
        turned = angle + 2 * np.pi * p * (0.9 + 1.0 * (1 - ring))
        pull = ring * (0.68 - 0.18 * p)
        swirl_x, swirl_y = 0.5 + pull * np.cos(turned), 0.5 + pull * np.sin(turned)
        whirl = smooth(p, 0.25 + 0.06 * a, 0.45 + 0.08 * a)
        settle = smooth(p, land, land + 0.2)
        px = wave_x + (swirl_x - wave_x) * whirl
        py = wave_y + (swirl_y - wave_y) * whirl
        return px + (home_x - px) * settle, py + (home_y - py) * settle, settle

    # Every inked pixel of every character, so that they can overlap while moving.
    inked = [np.nonzero(glyph > 40) for glyph in atlas.glyphs]
    sizes = np.array([len(rows_) for rows_, _ in inked])
    starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    ink_y, ink_x = (np.concatenate([part[k] for part in inked]) for k in (0, 1))
    ink = np.concatenate([g[at] for g, at in zip(atlas.glyphs, inked)]).astype(np.float32)
    owner = np.repeat(np.arange(n), sizes[index])
    first = np.cumsum(sizes[index]) - sizes[index]
    sample = np.arange(len(owner)) - first[owner] + starts[index][owner]
    off_x, off_y, strength = ink_x[sample], ink_y[sample], ink[sample]

    def draw(frame: np.ndarray, p: float, brightness: float) -> None:
        px, py, settle = places(p)
        left = np.rint(px * width - cell_w / 2).astype(int)[owner] + off_x
        top = np.rint(py * height - cell_h / 2).astype(int)[owner] + off_y
        seen = (left >= 0) & (left < width) & (top >= 0) & (top < height)
        level = (flying + (shade - flying) * settle[:, None]) * brightness
        value = level[owner[seen]] * strength[seen, None]
        frame[top[seen], left[seen]] = value

    for number in range(count):
        p = number / count
        frame = np.zeros((height, width, shade.shape[1]), dtype=np.uint8)
        draw(frame, max(p - 0.5 / count, 0), 0.4)  # a faint trail
        draw(frame, p, 1)
        yield frame if look == "color" else frame[:, :, 0]
