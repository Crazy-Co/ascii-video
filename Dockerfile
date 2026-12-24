FROM ubuntu:24.04

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg python3-venv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt
COPY app ./app

# Small machine: extra math threads only cost memory.
ENV PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1
RUN useradd --system visitor
USER visitor

# Jobs live in memory, so this must stay a single process.
CMD ["sh", "-c", "exec /venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
