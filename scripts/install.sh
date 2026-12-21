#!/bin/sh
# Create .env on first run, then start the Compose stack and the one-shot setup.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
cd "$ROOT"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed. See https://docs.docker.com/engine/install/" >&2
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose v2 is not installed. See https://docs.docker.com/compose/install/" >&2
  exit 1
fi

rand() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 24
    printf '\n'
    return
  fi
  tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24
  printf '\n'
}

fernet_key() {
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
    return
  fi
  docker run --rm python:3.11.14-slim-bookworm \
    python -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'
}

get_env() {
  awk -F= -v key="$1" '$1 == key { sub(/^[^=]*=/, ""); print; exit }' .env
}

set_env() {
  key=$1
  value=$2
  awk -v key="$key" -v value="$value" '
    BEGIN { found = 0 }
    index($0, key "=") == 1 { print key "=" value; found = 1; next }
    { print }
    END { if (!found) print key "=" value }
  ' .env > .env.tmp
  mv .env.tmp .env
}

if [ ! -f .env ]; then
  umask 077
  cp .env.example .env
  set_env POSTGRES_PASSWORD "$(rand)"
  set_env MM_ADMIN_PASSWORD "$(rand)"
  set_env DASHBOARD_PASSWORD "$(rand)"
  set_env SESSION_SECRET "$(rand)$(rand)"
  set_env FERNET_KEY "$(fernet_key)"
  chmod 600 .env
  echo "Created .env. The new passwords are in that file and were not printed."
else
  echo "Using the existing .env."
fi

OLLAMA_URL=$(get_env OLLAMA_URL || true)
PROFILES=$(get_env COMPOSE_PROFILES || true)

case "$OLLAMA_URL" in
  ""|http://ollama:11434)
    case ",$PROFILES," in
      *,gpu,*) ;;
      *)
        if [ -z "$PROFILES" ]; then
          PROFILES=ollama
        else
          PROFILES="$PROFILES,ollama"
        fi
        ;;
    esac
    ;;
  *)
    echo "Using an existing Ollama. The bundled Ollama container will not start."
    PROFILES=$(printf '%s\n' "$PROFILES" | tr ',' '\n' | awk '$0 != "" && $0 != "ollama" && $0 != "gpu"' | paste -sd, - || true)
    ;;
esac

set_env COMPOSE_PROFILES "$PROFILES"
export COMPOSE_PROFILES="$PROFILES"

docker compose up -d --build --wait postgres mattermost efferhub

case ",$PROFILES," in
  *,ollama,*) docker compose up -d --wait ollama ;;
esac
case ",$PROFILES," in
  *,gpu,*) docker compose up -d --wait ollama-gpu ;;
esac
case ",$PROFILES," in
  *,https,*) docker compose up -d caddy ;;
esac

docker compose up --no-deps --abort-on-container-exit --exit-code-from setup setup
