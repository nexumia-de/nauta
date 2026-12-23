# Nauta's sync service (docs/connect.md#running-the-service): standard
# library only, so the image is the Python base plus the package. No
# RUN step, so it builds for every platform without emulation.
# python 3.13-slim (Debian trixie)
FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f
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
