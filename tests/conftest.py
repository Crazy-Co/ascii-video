import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture(scope="session")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")

    def make(name, size, seconds, *extra, audio=False):
        sound = ["-f", "lavfi", "-i", f"sine=duration={seconds}"] if audio else []
        ffmpeg("-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={seconds}",
               *sound, "-pix_fmt", "yuv420p", *extra, d / name)

    make("wide.mp4", "640x360", 2, audio=True)
    make("tall.webm", "360x640", 1, "-deadline", "realtime")
    make("silent.avi", "320x240", 1)
    make("long.mp4", "160x120", 25)
    make("odd.mkv", "322x190", 1)
    ffmpeg("-display_rotation", "90", "-i", d / "wide.mp4", "-c", "copy", d / "rotated.mp4")
    # A stream-written file has no duration in its header.
    subprocess.run(
        f"ffmpeg -v error -i {d}/long.mp4 -c copy -f matroska - | cat > {d}/unknown-length.mkv",
        shell=True, check=True)
    (d / "fake.mp4").write_text("this is not a video")
    (d / "playlist.mp4").write_text(
        f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\nfile://{d}/wide.mp4\n#EXT-X-ENDLIST\n")
    (d / "concat.mp4").write_text(f"ffconcat version 1.0\nfile {d}/wide.mp4\n")
    ffmpeg("-f", "lavfi", "-i", "sine=duration=1", d / "sound-only.mp4")
    return d
