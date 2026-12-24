"""Turn a video file into an ASCII-art video. No web code lives here.

ffmpeg shrinks every frame to one pixel per character and pipes it in, NumPy
swaps each pixel for a pre-drawn character, and a second ffmpeg encodes the
result. Only one frame is in memory at a time.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterator

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_PATH = Path(__file__).parent / "fonts" / "JetBrainsMono-Bold.ttf"
# Enough different weights that neighbouring tones rarely share a character.
DEFAULT_CHARS = " .`'-,:;~_^\"!/=+*<>i?lcrtjvxzsunoeaJLCYXTZUOQ0dbpqkhmwMWB8&%$#@"
MAX_CHARS = 64
LOOKS = ("mono", "color")
# Character cell size in output pixels: smaller cells mean finer detail.
DETAILS = {"chunky": (10, 20), "normal": (7, 14), "fine": (5, 10)}

# Uploads are untrusted. Playlist-style formats can point ffmpeg at other files
# or URLs, so only plain containers and local reads are allowed.
SAFE_INPUT = [
    "-protocol_whitelist", "file",
    "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi",
]

FFMPEG = ["nice", "-n", "10", "ffmpeg", "-v", "error", "-nostdin", "-y"]


class ConversionError(Exception):
    """A problem whose message is safe and useful to show to the visitor."""


@dataclass(frozen=True)
class Limits:
    max_seconds: float = 20
    max_source_side: int = 4096
    output_side: int = 854
    max_fps: int = 15
    timeout: float = 900
    photo_seconds: float = 10
    max_photo_pixels: int = 50_000_000  # JPEGs, which can be opened at reduced size
    max_png_pixels: int = 20_000_000  # PNG and WebP, which must be opened whole


@dataclass(frozen=True)
class VideoInfo:
    width: int  # as displayed, after rotation and pixel shape are applied
    height: int
    fps: Fraction
    duration: float | None


def probe(path: Path, limits: Limits) -> VideoInfo:
    not_a_video = ConversionError(
        "We couldn't read that file. Try a common video or photo format, such as MP4, MOV, JPG or PNG."
    )
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", *SAFE_INPUT, "-select_streams", "V:0",
             "-show_streams", "-show_format", "-of", "json", str(path)],
            capture_output=True, timeout=60, check=True,
        )
        data = json.loads(result.stdout)
        stream = data["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
    except (subprocess.SubprocessError, ValueError, KeyError, IndexError):
        raise not_a_video from None
    if width < 2 or height < 2:
        raise not_a_video
    if max(width, height) > limits.max_source_side:
        raise ConversionError(
            f"This video is {width}×{height}. The largest size we can take is "
            f"{limits.max_source_side} pixels on the long side."
        )

    duration = _positive(data.get("format", {}).get("duration")) or _positive(
        stream.get("duration")
    )
    if duration and duration > limits.max_seconds + 0.5:
        raise ConversionError(
            f"This video is {duration:.0f} seconds long. The limit is "
            f"{limits.max_seconds:g} seconds, so trim it and try again."
        )

    pixel_shape = _ratio(stream.get("sample_aspect_ratio", "").replace(":", "/"))
    if pixel_shape:
        width = max(1, round(width * pixel_shape))
    rotation = next(
        (s["rotation"] for s in stream.get("side_data_list", []) if "rotation" in s), 0
    )
    if round(float(rotation)) % 180 == 90:
        width, height = height, width

    fps = _ratio(stream.get("avg_frame_rate")) or Fraction(limits.max_fps)
    return VideoInfo(width, height, min(fps, Fraction(limits.max_fps)), duration)


def _positive(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _ratio(value) -> Fraction | None:
    try:
        ratio = Fraction(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return ratio if ratio > 0 else None


def grid_size(info: VideoInfo, cell: tuple[int, int], output_side: int) -> tuple[int, int]:
    """Columns and rows that fit output_side while keeping the video's shape."""
    scale = output_side / max(info.width, info.height)
    cols = max(1, round(info.width * scale / cell[0]))
    rows = max(1, round(info.height * scale / cell[1]))
    return cols, rows


# --- characters -------------------------------------------------------------

@lru_cache(maxsize=8)
def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def _draw(char: str, cell: tuple[int, int]) -> np.ndarray:
    width, height = cell
    font = _font(round(width / 0.6))  # JetBrains Mono is 0.6 em wide
    image = Image.new("L", cell, 0)
    ascent, descent = font.getmetrics()
    ImageDraw.Draw(image).text((0, (height - ascent - descent) / 2), char, fill=255, font=font)
    return np.asarray(image, dtype=np.uint8)


def undrawable(chars: str) -> list[str]:
    """The characters our font has no picture for."""
    big = (24, 48)
    missing = _draw("\U0010ffff", big)
    return [
        c if c.isprintable() else "�" for c in dict.fromkeys(chars)
        if not (glyph := _draw(c, big)).any() or np.array_equal(glyph, missing)
    ]


def clean_chars(text: str) -> str:
    """Validate a custom character set. Raises ConversionError if unusable."""
    chars = "".join(dict.fromkeys(c for c in text if not c.isspace()))
    if not chars:
        return DEFAULT_CHARS
    if len(chars) > MAX_CHARS:
        raise ConversionError(f"Use at most {MAX_CHARS} different characters.")
    if bad := undrawable(chars):
        raise ConversionError(
            f"We can't draw: {' '.join(bad)}  "
            "Stick to letters, numbers and symbols."
        )
    # Shadows need an empty character or dark areas turn into a wall of text.
    return " " + chars


@dataclass(frozen=True)
class Atlas:
    glyphs: np.ndarray  # (characters, cell height, cell width), lightest first
    lookup: np.ndarray  # brightness 0-255 -> index into glyphs
    shade: np.ndarray  # brightness 0-255 -> how strongly to draw that glyph, 0-256
    chars: str


def build_atlas(chars: str, cell: tuple[int, int]) -> Atlas:
    """Draw each character and order the set by how much ink it uses."""
    glyphs = np.stack([_draw(c, cell) for c in chars])
    ink = glyphs.mean(axis=(1, 2))
    order = np.argsort(ink, kind="stable")
    glyphs, ink = glyphs[order], ink[order] / max(ink.max(), 1)
    # Use the lightest character that can reach a tone, then dim it to land on
    # that tone exactly. Gradients stay smooth even with two characters.
    tone = np.where(np.arange(256) < 8, 0, (np.arange(256) / 255) ** 1.1)
    lookup = np.minimum(np.searchsorted(ink, tone * 0.98), len(ink) - 1)
    shade = np.clip(tone / np.maximum(ink[lookup], 0.01), 0, 1) * 256
    return Atlas(glyphs, lookup, shade.astype(np.uint16), "".join(chars[i] for i in order))


def pick(
    pixels: np.ndarray, atlas: Atlas, look: str, swap: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Choose each cell's character and its strength, 0-256 (three values in color).

    swap optionally names a character for each cell, or -1 to choose by brightness.
    """
    gray = (pixels @ np.array([77, 150, 29], dtype=np.uint32)) >> 8
    index, shade = atlas.lookup[gray], atlas.shade[gray]
    if swap is not None:
        index = np.where(swap >= 0, swap, index)
        shade = np.where(swap >= 0, gray + 1, shade).astype(np.uint16)
    if look == "color":
        peak = np.maximum(pixels.max(axis=2, keepdims=True), 1).astype(np.uint32)
        shade = (pixels * shade[:, :, None].astype(np.uint32) // peak).astype(np.uint16)
    return index, shade


def render(
    pixels: np.ndarray, atlas: Atlas, look: str, swap: np.ndarray | None = None
) -> np.ndarray:
    """Turn (rows, cols, 3) RGB pixels into a finished frame."""
    rows, cols, _ = pixels.shape
    _, cell_h, cell_w = atlas.glyphs.shape
    index, shade = pick(pixels, atlas, look, swap)
    frame = atlas.glyphs[index]  # rows, cols, cell_h, cell_w
    frame = frame.transpose(0, 2, 1, 3).reshape(rows * cell_h, cols * cell_w)
    if look == "color":
        frame = frame[:, :, None]
    shade = shade.repeat(cell_h, axis=0).repeat(cell_w, axis=1)
    return ((shade * frame) >> 8).astype(np.uint8)


# --- pipeline ---------------------------------------------------------------

def convert(
    source: Path,
    target: Path,
    look: str = "mono",
    detail: str = "normal",
    chars: str = DEFAULT_CHARS,
    limits: Limits = Limits(),
    on_progress: Callable[[float], None] = lambda fraction: None,
    start: str = "none",
    message: str = "",
) -> None:
    """start names an opening to add before the video, which then plays in full."""
    from .openings import SECONDS, opening

    info = probe(source, limits)
    cell = DETAILS[detail]
    cols, rows = grid_size(info, cell, limits.output_side)
    atlas = build_atlas(chars, cell)
    fps = f"{info.fps.numerator}/{info.fps.denominator}"
    # Some files don't state their length, so the frame count is checked too.
    max_frames = int((limits.max_seconds + 0.5) * info.fps) + 1
    expected = max(1, int((info.duration or limits.max_seconds) * info.fps))
    intro = round(SECONDS.get(start, 0) * info.fps)
    decode = [
        *FFMPEG, "-threads", "1", *SAFE_INPUT, "-i", str(source),
        "-map", "0:V:0", "-t", str(limits.max_seconds + 2),
        "-vf", f"fps={fps},scale={cols}:{rows}:flags=area",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    decoder = subprocess.Popen(decode, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def frames() -> Iterator[np.ndarray]:
        size, count = cols * rows * 3, 0
        while len(raw := decoder.stdout.read(size)) == size:
            count += 1
            if count > max_frames:
                raise ConversionError(
                    f"This video is longer than {limits.max_seconds:g} seconds, "
                    "so trim it and try again."
                )
            pixels = np.frombuffer(raw, dtype=np.uint8).reshape(rows, cols, 3)
            if intro and count == 1:
                yield from opening(start, pixels, atlas, look, intro, message=message)
            yield render(pixels, atlas, look)
            on_progress(min(count / expected, 0.99))

    delay = ["-itsoffset", str(float(intro / info.fps))] if intro else []
    sound = [*delay, *SAFE_INPUT, "-vn", "-i", str(source)]
    try:
        encode(frames(), target, (cols * cell[0], rows * cell[1]), fps, look, limits, sound, decoder)
    finally:
        if decoder.poll() is None:
            decoder.kill()
        decoder.wait()
        decoder.stdout.close()
    on_progress(1.0)


def encode(
    frames: Iterator[np.ndarray],
    target: Path,
    size: tuple[int, int],
    fps: str,
    look: str,
    limits: Limits,
    sound: list[str] | None = None,
    feeder: subprocess.Popen | None = None,
) -> None:
    """Write frames to an MP4. feeder is a process to stop too if time runs out."""
    command = [
        *FFMPEG, "-f", "rawvideo", "-pix_fmt", "gray" if look == "mono" else "rgb24",
        "-s", f"{size[0]}x{size[1]}", "-framerate", fps, "-i", "pipe:0", *(sound or []),
        "-map", "0:v:0", *(["-map", "1:a:0?"] if sound else []),
        "-t", str(max(limits.max_seconds, limits.photo_seconds) + 5.5),
        # H.264 needs even dimensions; pad by a pixel when the grid is odd.
        "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-threads", "1",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
        "-map_metadata", "-1", "-movflags", "+faststart", str(target),
    ]
    timed_out = threading.Event()
    wrote_any = False
    with tempfile.TemporaryFile() as log:
        encoder = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log)

        def stop() -> None:
            timed_out.set()
            encoder.kill()
            if feeder:
                feeder.kill()

        timer = threading.Timer(limits.timeout, stop)
        timer.daemon = True
        timer.start()
        try:
            for frame in frames:
                encoder.stdin.write(frame.tobytes())
                wrote_any = True
            encoder.stdin.close()
            encoder.wait()
        except BrokenPipeError:
            pass  # the encoder died; reported below
        finally:
            timer.cancel()
            with contextlib.suppress(OSError):
                encoder.stdin.close()
            if encoder.poll() is None:
                encoder.kill()
            encoder.wait()
        log.seek(0)
        details = log.read()[-2000:].decode(errors="replace")

    if timed_out.is_set():
        raise ConversionError("This took too long to convert. Try a shorter or smaller file.")
    if not wrote_any:
        raise ConversionError("We couldn't find any pictures in that video. It may be damaged.")
    if encoder.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to encode: {details}")
