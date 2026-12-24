"""Turn a still photo into a short, looping ASCII animation."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
from PIL import Image, ImageOps

from .converter import (
    DEFAULT_CHARS, DETAILS, Atlas, ConversionError, Limits, VideoInfo,
    build_atlas, encode, grid_size, render,
)
from .openings import SECONDS, opening

MOTIONS = ("zoom", "wave", "type", "rain")
FORMATS = ("JPEG", "PNG", "WEBP")
OVERSAMPLE = 3  # source pixels kept per character, so zooming in stays sharp


def is_photo(path: Path) -> bool:
    with path.open("rb") as file:
        head = file.read(16)
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"avif"):
        raise ConversionError("We can't read HEIC or AVIF photos yet. Save it as a JPG and try again.")
    return (
        head.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))
        or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")
    )


def load(path: Path, limits: Limits, cell: tuple[int, int]) -> tuple[Image.Image, tuple[int, int]]:
    """Open a photo, shrunk to what the grid needs. Returns it with (cols, rows)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(path, formats=FORMATS)
        jpeg = image.format == "JPEG"
        if image.width * image.height > (limits.max_photo_pixels if jpeg else limits.max_png_pixels):
            raise ConversionError(
                f"This photo is {image.width}×{image.height}, which is too big for us. "
                f"Try a smaller copy{'' if jpeg else ', or save it as a JPG'}."
            )
        side = 2 * limits.output_side
        image.draft("RGB", (side, side))  # lets JPEGs load small in the first place
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA" if "transparency" in image.info else "RGB")
        image.thumbnail((side, side), Image.Resampling.BOX)
        image = ImageOps.exif_transpose(image)
        if image.mode == "RGBA":
            image = Image.alpha_composite(Image.new("RGBA", image.size, "black"), image)
        image = image.convert("RGB")
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise ConversionError("We couldn't read that photo. It may be damaged.") from None
    if min(image.size) < 2:
        raise ConversionError("That photo is too small to draw.")
    grid = grid_size(VideoInfo(*image.size, 0, None), cell, limits.output_side)
    image = image.resize((grid[0] * OVERSAMPLE, grid[1] * OVERSAMPLE), Image.Resampling.BOX)
    # Flat photos lose their detail in ASCII, so stretch the contrast a little.
    return ImageOps.autocontrast(image, cutoff=0.5, preserve_tone=True), grid


def frames(
    image: Image.Image, grid: tuple[int, int], atlas: Atlas, look: str, motion: str, count: int,
    intro: int = 0,
    start: str = "none",
    message: str = "",
) -> Iterator[np.ndarray]:
    """Every motion ends where it began, so the video loops cleanly.

    intro is how many extra frames the opening named by start gets before the motion starts.

    app/static/preview.js draws the same motions in the browser. Change both together.
    """
    cols, rows = grid
    random = np.random.default_rng(7)
    noise = random.random((rows, cols))
    y, x = np.mgrid[0:rows, 0:cols]
    across, down = (x + 0.5) / cols, (y + 0.5) / rows
    speed, offset = random.integers(2, 6, cols), random.random(cols)
    still = np.asarray(image.resize(grid, Image.Resampling.BOX))
    sharp = np.asarray(image)

    for number in range(count):
        t = number / count  # 0 to 1 through the loop
        turn = 2 * np.pi * t
        pixels, swap = still, None

        if motion == "zoom":
            scale = 1 / (1 + 0.2 * (1 - np.cos(turn)))
            left = (1 - scale) * (0.5 + 0.25 * np.sin(turn))
            top = (1 - scale) * 0.45
            box = (left * image.width, top * image.height,
                   (left + scale) * image.width, (top + scale) * image.height)
            pixels = np.asarray(image.resize(grid, Image.Resampling.BOX, box=box))

        elif motion == "wave":
            u = 0.5 + (across - 0.5) * 0.94 + 0.022 * np.sin(2 * np.pi * (down * 2 - t * 3))
            v = 0.5 + (down - 0.5) * 0.94 + 0.022 * np.sin(2 * np.pi * (across * 1.5 + t * 2))
            pixels = sharp[
                np.clip(v * sharp.shape[0], 0, sharp.shape[0] - 1).astype(int),
                np.clip(u * sharp.shape[1], 0, sharp.shape[1] - 1).astype(int),
            ]

        elif motion == "type":
            # Types itself in, holds, then clears away.
            order = down * 0.75 + across * 0.05 + noise * 0.2
            typed = np.minimum(t / 0.4, (1 - t) / 0.12) * 1.15 - order
            settling = (typed > 0) & (typed < 0.12)
            swap = np.where(settling, random.integers(1, len(atlas.chars), (rows, cols)), -1)
            pixels = np.where((typed > 0)[:, :, None], still, 0)
            pixels = np.where(settling[:, :, None], np.maximum(pixels, 150), pixels).astype(np.uint8)

        elif motion == "rain":
            behind = ((t * speed + offset) % 1)[None, :] * 1.5 - down  # distance below the drop
            glow = np.where(behind >= 0, np.exp(-behind * 4.5), 0)
            head = (behind >= 0) & (behind < 1.5 / rows)
            lit = still * (0.55 + 0.9 * glow)[:, :, None] + (45 * glow)[:, :, None]
            pixels = np.where(head[:, :, None], 235, np.clip(lit, 0, 255)).astype(np.uint8)
            flicker = head | ((glow > 0.25) & (random.random((rows, cols)) < 0.06))
            swap = np.where(flicker, random.integers(1, len(atlas.chars), (rows, cols)), -1)

        if intro and number == 0:
            yield from opening(start, pixels, atlas, look, intro, swap, message)
        yield render(pixels, atlas, look, swap)


def animate(
    source: Path,
    target: Path,
    motion: str = "zoom",
    look: str = "mono",
    detail: str = "normal",
    chars: str = DEFAULT_CHARS,
    limits: Limits = Limits(),
    on_progress: Callable[[float], None] = lambda fraction: None,
    start: str = "none",
    message: str = "",
) -> None:
    cell = DETAILS[detail]
    image, grid = load(source, limits, cell)
    atlas = build_atlas(chars, cell)
    count = max(1, round(limits.photo_seconds * limits.max_fps))
    # The opening is part of the ten seconds. "type" starts from nothing already.
    seconds = 0 if motion == "type" else SECONDS.get(start, 0)
    intro = min(round(seconds * limits.max_fps), count // 2)

    made = frames(image, grid, atlas, look, motion, count - intro, intro, start, message)

    def counted() -> Iterator[np.ndarray]:
        for done, frame in enumerate(made, 1):
            yield frame
            on_progress(min(done / count, 0.99))

    encode(counted(), target, (grid[0] * cell[0], grid[1] * cell[1]), str(limits.max_fps), look, limits)
    on_progress(1.0)
