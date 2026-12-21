FROM python:3.11.14-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        util-linux \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin efferhub \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv/efferhub

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install --upgrade pip && pip install --no-cache-dir . \
    && apt-get update \
    && apt-get purge -y build-essential \
    && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh \
    && mkdir -p /srv/efferhub/data \
    && chown -R efferhub:efferhub /srv/efferhub

ENV EFFERHUB_HOST=0.0.0.0 \
    EFFERHUB_PORT=8000 \
    EFFERHUB_DATA_DIR=/srv/efferhub/data

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
