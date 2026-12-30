FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# ffmpeg: audio extraction for lesson recordings and spoken answers (stages 7–8)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

# Dependencies first, in their own layer: a code change then rebuilds (and the
# server downloads) only the small layer with the code below.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" \
        > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

# The app runs from /app (uvicorn, alembic and `python -m app.cli` import ./app),
# so non-Python files such as the IELTS prompt are always next to the code.
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# MEDIA_DIR on the server is a named volume mounted here; creating the folder in
# the image makes Docker give the new volume to the `app` user.
RUN useradd --system --uid 10001 app && mkdir -p /app/media && chown -R app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
# Production start: migrations, then one uvicorn process (the background queue
# lives inside it, README §8.2). Only Caddy can reach the API, so forwarded
# headers from any address are trusted. Local dev overrides this command.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli seed-exams && python -m app.cli seed-vocab && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips '*' --no-server-header"]
