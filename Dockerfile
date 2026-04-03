FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    EXPORT_DIR=/data/exports \
    ARTIFACTS_DIR=/data/artifacts \
    TIMEZONE=Europe/Berlin \
    RUN_TIME=04:00 \
    HEADLESS=true

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN apt-get update && apt-get install -y --no-install-recommends xauth && rm -rf /var/lib/apt/lists/*
RUN pip install .
RUN python -m playwright install --with-deps chromium
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

VOLUME ["/data/exports", "/data/artifacts"]

ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["download"]
