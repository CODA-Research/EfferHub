FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/efferhub

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY src ./src

RUN pip install --upgrade pip && pip install --no-cache-dir .

RUN mkdir -p /srv/efferhub/data

ENV EFFERHUB_HOST=0.0.0.0 \
    EFFERHUB_PORT=8000 \
    EFFERHUB_DATA_DIR=/srv/efferhub/data

EXPOSE 8000

CMD ["efferhub", "serve"]
