# Nauta's sync service (docs/connect.md#running-the-service): standard
# library only, so the image is the Python base plus the package. No
# RUN step, so it builds for every platform without emulation.
# python 3.13-slim (Debian trixie)
FROM python:3.15-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a
LABEL org.opencontainers.image.source="https://github.com/nexumia-de/nauta" \
      org.opencontainers.image.description="Nauta sync service: play on another device and listen together" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"
COPY nauta_sync /app/nauta_sync
WORKDIR /app
ENV PYTHONUNBUFFERED=1 NAUTA_SYNC_PORT=8080
EXPOSE 8080
USER 65534:65534
HEALTHCHECK --interval=30s --timeout=5s \
  CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['NAUTA_SYNC_PORT'] + '/health', timeout=4)"]
CMD ["python", "-m", "nauta_sync"]
