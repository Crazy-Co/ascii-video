import numpy as np
import pytest
from PIL import Image

from app import photo
from app.converter import DEFAULT_CHARS, ConversionError, Limits, build_atlas, render
from app.openings import SECONDS, clean_message, opening
from test_api import client, finish  # noqa: F401
from test_converter import inspect


@pytest.fixture(scope="module")
def photos(tmp_path_factory):
    d = tmp_path_factory.mktemp("photos")
    ramp = np.linspace(0, 255, 600 * 400 * 3).reshape(400, 600, 3).astype(np.uint8)
    image = Image.fromarray(ramp)
    image.save(d / "wide.jpg")
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways, as phones do
    image.save(d / "turned.jpg", exif=exif)
    image.convert("RGBA").save(d / "alpha.png")
    image.convert("P").save(d / "palette.png")
    image.save(d / "wide.webp")
    Image.new("RGB", (1, 1)).save(d / "tiny.png")
    (d / "cut.jpg").write_bytes((d / "wide.jpg").read_bytes()[:900])
    (d / "phone.heic").write_bytes(b"\0\0\0\x18ftypheic" + b"\0" * 40)
    return d


@pytest.mark.parametrize("name,motion,look,tall", [
    ("wide.jpg", "zoom", "color", False), ("turned.jpg", "wave", "mono", True),
    ("alpha.png", "type", "color", False), ("palette.png", "rain", "mono", False),
    ("wide.webp", "rain", "color", False),
])
def test_ten_second_video(photos, tmp_path, name, motion, look, tall):
    seen = []
    photo.animate(photos / name, tmp_path / "o.mp4", motion, look, on_progress=seen.append)
    streams, duration = inspect(tmp_path / "o.mp4")
    assert duration == pytest.approx(10, abs=0.1) and "audio" not in streams
    assert (streams["video"]["height"] > streams["video"]["width"]) == tall
    assert seen == sorted(seen) and seen[-1] == 1


@pytest.mark.parametrize("motion", photo.MOTIONS)
def test_motions_move_and_loop(photos, motion):
    cell = (7, 14)
    image, grid = photo.load(photos / "wide.jpg", Limits(), cell)
    made = [f.astype(int) for f in photo.frames(image, grid, build_atlas(" 01", cell), "mono", motion, 60)]
    step = max(np.abs(a - b).mean() for a, b in zip(made, made[1:]))
    assert max(np.abs(made[0] - frame).mean() for frame in made) > 1
    assert np.abs(made[-1] - made[0]).mean() <= step * 1.2


@pytest.mark.parametrize("name,message", [
    ("tiny.png", "too small"), ("cut.jpg", "damaged"), ("phone.heic", "HEIC"),
])
def test_rejects(photos, tmp_path, name, message):
    with pytest.raises(ConversionError, match=message):
        photo.is_photo(photos / name)
        photo.animate(photos / name, tmp_path / "o.mp4")


def test_rejects_huge_photo(photos, tmp_path):
    with pytest.raises(ConversionError, match="too big"):
        photo.animate(photos / "wide.jpg", tmp_path / "o.mp4", limits=Limits(max_photo_pixels=1000))


@pytest.mark.parametrize("start,motion", [("birds", "rain"), ("name", "zoom"), ("bang", "type")])
def test_openings_fit_in_ten_seconds(photos, tmp_path, start, motion):
    photo.animate(photos / "wide.jpg", tmp_path / "o.mp4", motion, "color", start=start, message="Hi")
    assert inspect(tmp_path / "o.mp4")[1] == pytest.approx(10, abs=0.1)


@pytest.mark.parametrize("look", ["mono", "color"])
@pytest.mark.parametrize("kind", SECONDS)
def test_openings_form_the_picture(photos, kind, look):
    cell = (7, 14)
    image, grid = photo.load(photos / "wide.jpg", Limits(), cell)
    atlas = build_atlas(DEFAULT_CHARS, cell)
    pixels = np.asarray(image.resize(grid))
    made = [f.astype(int) for f in opening(kind, pixels, atlas, look, 52, message="Happy Birthday Maa")]
    goal = render(pixels, atlas, look).astype(int)
    assert made[0].shape == goal.shape
    assert np.abs(made[-1] - goal).mean() < 3 < np.abs(made[25] - goal).mean()


def test_message_is_checked():
    assert clean_message("  Happy   Birthday ") == "Happy Birthday"
    for text, reason in [(" ", "Type a name"), ("x" * 31, "30"), ("hi 🎂", "can't draw")]:
        with pytest.raises(ConversionError, match=reason):
            clean_message(text)


def test_png_limit_is_lower_and_suggests_jpg(photos, tmp_path):
    with pytest.raises(ConversionError, match="JPG"):
        photo.animate(photos / "alpha.png", tmp_path / "o.mp4", limits=Limits(max_png_pixels=1000))


def test_api_accepts_photos(client, photos):  # noqa: F811
    data = (photos / "wide.jpg").read_bytes()
    job = finish(client, client.post("/api/jobs?motion=rain&opening=swirl", content=data).json()["id"])
    assert job["status"] == "done", job
    assert "Type a name" in client.post("/api/jobs?opening=name", content=data).json()["detail"]
    assert client.post("/api/jobs?motion=nope", content=data).status_code == 422
