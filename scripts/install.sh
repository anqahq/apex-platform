#!/bin/sh
# Apex installer: writes .env (never overwrites one), pulls the release images, starts the stack.
#   ./scripts/install.sh [--non-interactive] [--no-start]
#   curl -fsSL https://raw.githubusercontent.com/anqahq/apex-platform/main/scripts/install.sh | sh
#
# Non-interactive variables:
#   APEX_INSTALL_MODE       local | cloud                 (default local)
#   APEX_LOCAL_MODEL        Ollama model                  (default qwen2.5:3b)
#   APEX_BOOTSTRAP_PROVIDER cloud provider                (default openai)
#   APEX_BOOTSTRAP_MODEL    cloud model                   (default gpt-4o-mini)
#   APEX_BOOTSTRAP_API_KEY  cloud API key (required for cloud)
#   APEX_INSTALL_DIR        target directory              (default: this repo, else ./apex)
#   APEX_PORT, APEX_VERSION as in docker-compose.release.yml
set -eu

RAW_BASE="https://raw.githubusercontent.com/anqahq/apex-platform/main"
COMPOSE_FILE_NAME="docker-compose.release.yml"

interactive=1
start=1
for arg in "$@"; do
  case "$arg" in
    --non-interactive) interactive=0 ;;
    --no-start) start=0 ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }

script_dir=$(cd "$(dirname "$0")" 2>/dev/null && pwd || true)
default_dir="$PWD/apex"
if [ -n "$script_dir" ] && [ -f "$script_dir/../$COMPOSE_FILE_NAME" ]; then
  default_dir=$(cd "$script_dir/.." && pwd)
fi
install_dir="${APEX_INSTALL_DIR:-$default_dir}"
mkdir -p "$install_dir"
cd "$install_dir"

if [ ! -f "$COMPOSE_FILE_NAME" ]; then
  if [ -n "$script_dir" ] && [ -f "$script_dir/../$COMPOSE_FILE_NAME" ]; then
    cp "$script_dir/../$COMPOSE_FILE_NAME" "$COMPOSE_FILE_NAME"
  else
    command -v curl >/dev/null 2>&1 || die "curl is needed to download $COMPOSE_FILE_NAME"
    curl -fsSL "$RAW_BASE/$COMPOSE_FILE_NAME" -o "$COMPOSE_FILE_NAME" || die "could not download $COMPOSE_FILE_NAME"
  fi
fi

if [ "$start" = 1 ]; then
  command -v docker >/dev/null 2>&1 || die "docker is not installed (https://docs.docker.com/get-docker/)"
  docker compose version >/dev/null 2>&1 || die "docker compose v2 is not available"
fi

# --- secret generation (no Python needed) ---
command -v openssl >/dev/null 2>&1 || die "openssl is needed to generate secrets"
rand_hex() { openssl rand -hex "$1"; }
# Fernet key: 32 random bytes, urlsafe base64 (with padding)
fernet_key() { openssl rand 32 | openssl base64 -A | tr '+/' '-_'; }

# Under `curl | sh` stdin is the script, so prompts read from the terminal.
tty_in=/dev/stdin
[ -t 0 ] || tty_in=/dev/tty

ask() { # ask VAR "prompt" default
  printf '%s [%s]: ' "$2" "$3" >&2
  read -r answer < "$tty_in" || answer=""
  printf '%s' "${answer:-$3}"
}

write_env() {
  mode="${APEX_INSTALL_MODE:-}"
  if [ -z "$mode" ]; then
    if [ "$interactive" = 1 ]; then
      echo "Which model should Apex use?" >&2
      echo "  1) local model (Ollama, ~2 GB download, runs on this machine, slow on CPU)" >&2
      echo "  2) cloud key (OpenAI, Anthropic, Groq, ...)" >&2
      choice=$(ask choice "Choose 1 or 2" 1)
      case "$choice" in 2|cloud) mode=cloud ;; *) mode=local ;; esac
    else
      mode=local
    fi
  fi

  provider="" model="" base_url="" api_key="" extra=""
  case "$mode" in
    local)
      provider=ollama
      model="${APEX_LOCAL_MODEL:-qwen2.5:3b}"
      base_url="http://ollama:11434"
      extra="APEX_ALLOW_PRIVATE_MODEL_URLS=true
COMPOSE_PROFILES=local
APEX_LOCAL_MODEL=$model"
      ;;
    cloud)
      provider="${APEX_BOOTSTRAP_PROVIDER:-}"
      model="${APEX_BOOTSTRAP_MODEL:-}"
      api_key="${APEX_BOOTSTRAP_API_KEY:-}"
      if [ "$interactive" = 1 ]; then
        [ -n "$provider" ] || provider=$(ask provider "Provider (openai, anthropic, groq, openrouter)" openai)
        [ -n "$model" ] || model=$(ask model "Model" gpt-4o-mini)
        if [ -z "$api_key" ]; then
          printf 'API key (input hidden): ' >&2
          stty -echo 2>/dev/null || true
          read -r api_key < "$tty_in" || api_key=""
          stty echo 2>/dev/null || true
          echo >&2
        fi
      fi
      [ -n "$provider" ] || provider=openai
      [ -n "$model" ] || model=gpt-4o-mini
      [ -n "$api_key" ] || die "cloud mode needs APEX_BOOTSTRAP_API_KEY"
      ;;
    *) die "APEX_INSTALL_MODE must be local or cloud" ;;
  esac

  umask 077
  tmp=$(mktemp ".env.XXXXXX")
  {
    echo "# Written by scripts/install.sh. Keep this file private (mode 600)."
    echo "SECRET_KEY=$(rand_hex 32)"
    echo "POSTGRES_PASSWORD=$(rand_hex 24)"
    echo "APEX_ENCRYPTION_KEY=$(fernet_key)"
    echo "APEX_PORT=${APEX_PORT:-3000}"
    echo "APEX_VERSION=${APEX_VERSION:-latest}"
    echo "PUBLIC_BASE_URL=http://localhost:${APEX_PORT:-3000}"
    echo "PORTAL_URL=http://localhost:${APEX_PORT:-3000}"
    echo "APEX_BOOTSTRAP_PROVIDER=$provider"
    echo "APEX_BOOTSTRAP_MODEL=$model"
    echo "APEX_BOOTSTRAP_BASE_URL=$base_url"
    echo "APEX_BOOTSTRAP_API_KEY=$api_key"
    [ -z "$extra" ] || echo "$extra"
  } > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" .env
  echo "Wrote $install_dir/.env (mode 600)." >&2
}

if [ -f .env ]; then
  echo ".env exists, keeping it." >&2
else
  write_env
fi

if [ "$start" = 0 ]; then
  echo "Skipping start (--no-start)." >&2
  exit 0
fi

compose() { docker compose -f "$COMPOSE_FILE_NAME" "$@"; }

compose pull
compose up -d

echo "Waiting for Apex to become healthy (the first start downloads models, this can take a few minutes)..." >&2
tries=0
until compose exec -T apex curl -fsS http://localhost:8000/health >/dev/null 2>&1; do
  tries=$((tries + 1))
  [ "$tries" -lt 150 ] || die "Apex did not become healthy; check: docker compose -f $COMPOSE_FILE_NAME logs apex"
  sleep 4
done

port=$(sed -n 's/^APEX_PORT=//p' .env | tail -n 1)
echo "Apex is running: http://localhost:${port:-3000}"
echo "Register the first account there; it becomes the owner."
