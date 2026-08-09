# The hosted Phantom: the API, the phone app, and the reminder loop.
#
# Deliberately without faster-whisper, sounddevice or numpy — the phone does its
# own speech recognition, so the image stays small and 256MB of RAM is enough.
# `phantom listen` and audio upload are laptop-only features.

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PHANTOM_HOME=/data \
    PHANTOM_PORT=8080 \
    PHANTOM_SPEAK=false

WORKDIR /app

COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt

COPY phantom/ ./phantom/

RUN mkdir -p /data
VOLUME ["/data"]
EXPOSE 8080

CMD ["uvicorn", "phantom.server:app_from_env", "--factory", \
     "--host", "0.0.0.0", "--port", "8080", "--log-level", "warning"]
