# plainsight, self-hosted. Build: docker compose up -d --build
# The app still binds 127.0.0.1 inside the container; use host networking (see compose.yaml)
# or a reverse proxy you control. The XDG dirs keep config and history in the mounted volumes.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    XDG_CONFIG_HOME=/config \
    XDG_DATA_HOME=/data \
    HOME=/home/plainsight \
    PLAINSIGHT_PORT=8777

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --no-cache-dir . \
 && useradd --create-home --uid 1000 --shell /usr/sbin/nologin plainsight \
 && mkdir -p /config /data \
 && chown -R plainsight:plainsight /config /data

USER plainsight
EXPOSE 8777

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request; p=os.environ.get('PLAINSIGHT_PORT','8777'); sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{p}/api/health', timeout=4).status == 200 else 1)"]

ENTRYPOINT ["plainsight"]
CMD ["serve", "--no-browser", "--port", "8777"]
