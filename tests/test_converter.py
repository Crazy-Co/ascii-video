import json
import subprocess

import numpy as np
import pytest

from app import converter
from app.converter import ConversionError, Limits, build_atlas, clean_chars, convert, probe, render


def inspect(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
        capture_output=True, check=True).stdout
    data = json.loads(out)
    streams = {s["codec_type"]: s for s in data["streams"]}
    return streams, float(data["format"]["duration"])


def test_characters_are_ordered_by_ink():
    chars = build_atlas("@. #:", (8, 16)).chars
    assert chars[0] == " " and chars[1] == "."
    assert set(chars[-2:]) == {"@", "#"}


@pytest.mark.parametrize("chars", [converter.DEFAULT_CHARS, " 01", " @"])
def test_brighter_pixels_never_get_less_ink(chars):
    atlas = build_atlas(chars, (8, 16))
    assert atlas.lookup[0] == 0 and atlas.lookup[255] == len(chars) - 1
    assert (np.diff(atlas.lookup) >= 0).all()


def test_black_is_empty_and_white_is_dense():
    atlas = build_atlas(converter.DEFAULT_CHARS, (8, 16))
    pixels = np.zeros((1, 2, 3), np.uint8)
    pixels[0, 1] = 255
    frame = render(pixels, atlas, "mono")
    assert frame.shape == (16, 16)
    assert frame[:, :8].max() == 0 and frame[:, 8:].max() > 200


def test_color_keeps_the_hue():
    atlas = build_atlas(converter.DEFAULT_CHARS, (8, 16))
    frame = render(np.full((2, 2, 3), (200, 0, 0), np.uint8), atlas, "color")
    assert frame.shape == (32, 16, 3)
    assert frame[..., 0].max() > 200 and frame[..., 1:].max() == 0


def test_custom_characters():
    assert clean_chars("  ") == converter.DEFAULT_CHARS
    assert clean_chars("1 010") == " 10"
    for bad in ("a😀", "\u200b", "".join(map(chr, range(33, 126)))):
        with pytest.raises(ConversionError):
            clean_chars(bad)


@pytest.mark.parametrize("name,look,detail,orientation,audio,seconds", [
    ("wide.mp4", "mono", "normal", "wide", True, 2),
    ("wide.mp4", "color", "fine", "wide", True, 2),
    ("tall.webm", "color", "chunky", "tall", False, 1),
    ("rotated.mp4", "mono", "normal", "tall", True, 2),
    ("silent.avi", "mono", "chunky", "wide", False, 1),
    ("odd.mkv", "mono", "fine", "wide", False, 1),
])
def test_convert(clips, tmp_path, name, look, detail, orientation, audio, seconds):
    seen = []
    convert(clips / name, tmp_path / "o.mp4", look, detail, on_progress=seen.append)
    streams, duration = inspect(tmp_path / "o.mp4")
    video = streams["video"]
    assert (video["codec_name"], video["pix_fmt"]) == ("h264", "yuv420p")
    assert (video["width"] > video["height"]) == (orientation == "wide")
    assert max(video["width"], video["height"]) <= 864
    assert ("audio" in streams) == audio
    assert duration == pytest.approx(seconds, abs=0.2)
    assert seen == sorted(seen) and seen[-1] == 1


@pytest.mark.parametrize("name,message", [
    ("long.mp4", "25 seconds"),
    ("unknown-length.mkv", "longer than 20"),
    ("fake.mp4", "couldn't read"),
    ("playlist.mp4", "couldn't read"),
    ("concat.mp4", "couldn't read"),
    ("sound-only.mp4", "couldn't read"),
])
def test_rejects(clips, tmp_path, name, message):
    with pytest.raises(ConversionError, match=message):
        convert(clips / name, tmp_path / "o.mp4")


def test_rejects_huge_pictures_and_slow_jobs(clips, tmp_path):
    with pytest.raises(ConversionError, match="largest size"):
        probe(clips / "wide.mp4", Limits(max_source_side=500))
    with pytest.raises(ConversionError, match="too long to convert"):
        convert(clips / "wide.mp4", tmp_path / "o.mp4", limits=Limits(timeout=0.01))


def test_swirl_plays_before_the_video_and_its_sound(tmp_path):
    source, target = tmp_path / "in.mp4", tmp_path / "out.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:d=2:r=15",
         "-f", "lavfi", "-i", "sine=d=2", "-shortest", str(source)], check=True)
    converter.convert(source, target, start="swirl")
    assert inspect(target)[1] == pytest.approx(5.5, abs=0.2)
    sound = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(target), "-af", "aresample=async=1:first_pts=0",
         "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    loud = np.abs(np.frombuffer(sound, dtype=np.int16)) > 500
    assert loud.argmax() / 8000 == pytest.approx(3.5, abs=0.1)
