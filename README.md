# ASCII video maker

A small website that turns a short video into moving text art. Open the page, choose a video, pick a look, download the result. No accounts, no database, no paid services.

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

- One video is converted at a time and others wait in line.
- If the server restarts, videos in progress are lost and need uploading again.
- Render includes a limited amount of free monthly traffic. Finished 20-second videos are roughly 5–10 MB, and each is sent for both preview and download.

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
| `KEEP_MINUTES` | 30 | How long results can be downloaded |

Jobs are kept in memory, so run a single instance with a single worker.

## How it works

`app/converter.py` asks ffmpeg to shrink each frame to one pixel per character, converts it to grayscale, and swaps every pixel for a character that uses a matching amount of ink. ffmpeg then packs the frames and the original sound into an MP4. `app/jobs.py` is the waiting line, `app/main.py` the web server, and `app/static/` the page.

The bundled JetBrains Mono font is under the SIL Open Font License (`app/fonts/OFL.txt`).
