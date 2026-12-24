# ASCII video maker

A small website that turns photos and short videos into moving text art. Open the page, choose a file, see a live preview, download the result. Photos become a 10-second looping video with a zoom, wave, typing or rain animation. An optional opening of 3.5 to 4.5 seconds comes first: characters swirl, explode, flock like birds or spell a message, then assemble into the picture. No accounts, no database, no paid services.

## Put it online for free

You need a free [GitHub](https://github.com) account and a free [Render](https://render.com) account.

1. Put this folder in a new GitHub repository.
2. In Render, choose **New → Blueprint** and connect that repository. Render reads `render.yaml`, which selects the free plan.
3. Confirm. The first build takes a few minutes. Render then gives you a web address to share.

If Render ever shows a price while you set this up, check that the plan is **Free**.

### What to expect on the free plan

- It sleeps after 15 minutes without visitors. The next visit takes about a minute to load.
- It is slow, because the free plan is a tenth of a processor. Measured with the same limits on another machine, a full 20-second clip took:

  | Source video | Time |
  |---|---|
  | 720p | about 2¼ minutes |
  | 1080p | about 2¾ minutes |
  | 4K | about 6 minutes |

- A photo should take one to two minutes. That is an estimate from processor time, not a test on Render.
- Photos can be up to 50 megapixels as JPG, or 20 as PNG or WebP. HEIC isn't supported.
- One video is converted at a time and others wait in line.
- If the server restarts, videos in progress are lost and need uploading again.
- Render includes a limited amount of free monthly traffic. Finished videos are roughly 2–15 MB.

## Run it on your computer

With [Docker](https://www.docker.com):

    docker build -t ascii-video .
    docker run --rm -p 8000:8000 ascii-video

Or with Python 3.12+ and [ffmpeg](https://ffmpeg.org) installed:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/uvicorn app.main:app

Then open <http://localhost:8000>. Run the tests with `.venv/bin/python -m pytest`.

## Settings

Set these as environment variables. All are optional.

| Name | Default | Meaning |
|---|---|---|
| `MAX_SECONDS` | 20 | Longest video accepted |
| `MAX_UPLOAD_MB` | 50 | Largest file accepted |
| `OUTPUT_SIZE` | 854 | Long side of the result, in pixels |
| `MAX_FPS` | 15 | Frames per second of the result |
| `MAX_WAITING` | 5 | Videos uploading, waiting or converting at once |
| `TIMEOUT_SECONDS` | 900 | Give up on a conversion after this long |
| `UPLOAD_TIMEOUT_SECONDS` | 600 | Give up on an upload after this long |
| `PHOTO_SECONDS` | 10 | Length of a video made from a photo |
| `KEEP_MINUTES` | 30 | How long results can be downloaded |

Jobs are kept in memory, so run a single instance with a single worker.

## How it works

`app/converter.py` asks ffmpeg to shrink each frame to one pixel per character, converts it to grayscale, and swaps every pixel for a character that uses a matching amount of ink. ffmpeg then packs the frames and the original sound into an MP4. `app/photo.py` animates still photos with the same characters. `app/openings.py` draws the openings. `app/jobs.py` is the waiting line, `app/main.py` the web server, and `app/static/` the page. `app/static/preview.js` redraws the same look in the browser for the live preview, so change it together with the Python.

The bundled JetBrains Mono and Onest fonts are under the SIL Open Font License (`app/fonts/OFL.txt` and `app/fonts/Onest-LICENSE.txt`).
