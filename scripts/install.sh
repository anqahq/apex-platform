#!/bin/sh
# Apex installer: writes .env (never overwrites one), pulls the release images, starts the stack.
#   ./scripts/install.sh [--non-interactive] [--no-start]
#   curl -fsSL https://raw.githubusercontent.com/anqahq/apex-platform/main/scripts/install.sh | sh
#
# Non-interactive variables:
#   APEX_INSTALL_MODE       local | cloud                 (default local)
#   APEX_LOCAL_MODEL        Ollama model                  (default qwen2.5:3b)
#   APEX_BOOTSTRAP_PROVIDER openai | anthropic | groq | openrouter   (default openai)
#   APEX_BOOTSTRAP_MODEL    cloud model                   (default per provider)
#   APEX_BOOTSTRAP_API_KEY  cloud API key (required for cloud)
#   APEX_INSTALL_DIR        target directory              (default: this repo, else ./apex)
#   APEX_PORT, APEX_BIND, APEX_VERSION as in docker-compose.release.yml
set -eu

RAW_BASE="https://raw.githubusercontent.com/anqahq/apex-platform/main"
COMPOSE_FILE_NAME="docker-compose.release.yml"

interactive=1
start=1
for arg in "$@"; do
  case "$arg" in
    --non-interactive) interactive=0 ;;
    --no-start) start=0 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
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

tmp=""
echo_off=0
cleanup() {
  [ "$echo_off" = 0 ] || stty echo 2>/dev/null || true
  [ -z "$tmp" ] || rm -f "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

default_model_for() {
  case "$1" in
    anthropic) echo claude-3-5-haiku-latest ;;
    groq) echo llama-3.1-8b-instant ;;
    openrouter) echo openai/gpt-4o-mini ;;
    *) echo gpt-4o-mini ;;
  esac
}

# Compose .env: single quotes keep `$` literal; a single quote inside a value cannot be escaped.
kv() { # kv NAME VALUE
  case "$2" in *"'"*) die "$1 must not contain a single quote" ;; esac
  printf "%s='%s'\n" "$1" "$2"
}

gen() { # gen NAME cmd args...: run the generator, fail loudly when it yields nothing
  gen_name="$1"; shift
  gen_out=$("$@") || die "could not generate $gen_name"
  [ -n "$gen_out" ] || die "could not generate $gen_name"
  printf '%s' "$gen_out"
}

ask() { # ask VAR "prompt" default
  printf '%s [%s]: ' "$2" "$3" >&2
  read -r answer < "$tty_in" || answer=""
  printf '%s' "${answer:-$3}"
}

write_env() {
  mode="${APEX_INSTALL_MODE:-}"
  if [ -z "$mode" ]; then
    if [ "$interactive" = 0 ]; then
      mode=local
    elif (: < "$tty_in") 2>/dev/null; then
      echo "Which model should Apex use?" >&2
      echo "  1) local model (Ollama, ~2 GB download, runs on this machine, slow on CPU)" >&2
      echo "  2) cloud key (OpenAI, Anthropic, Groq, ...)" >&2
      choice=$(ask choice "Choose 1 or 2" 1)
      case "$choice" in 2|cloud) mode=cloud ;; *) mode=local ;; esac
    else
      die "no terminal to ask on; pass --non-interactive (with APEX_INSTALL_MODE=local|cloud) or run from a terminal"
    fi
  fi

  provider="" model="" base_url="" api_key="" extra=""
  case "$mode" in
    local)
      provider=ollama
      model="${APEX_LOCAL_MODEL:-qwen2.5:3b}"
      base_url="http://ollama:11434/v1"
      extra="APEX_ALLOW_PRIVATE_MODEL_URLS='true'
COMPOSE_PROFILES='local'
APEX_LOCAL_MODEL='$model'"
      ;;
    cloud)
      provider="${APEX_BOOTSTRAP_PROVIDER:-}"
      model="${APEX_BOOTSTRAP_MODEL:-}"
      api_key="${APEX_BOOTSTRAP_API_KEY:-}"
      if [ "$interactive" = 1 ]; then
        [ -n "$provider" ] || provider=$(ask provider "Provider (openai, anthropic, groq, openrouter)" openai)
        case "$provider" in openai|anthropic|groq|openrouter) ;; *) die "unsupported provider: $provider" ;; esac
        [ -n "$model" ] || model=$(ask model "Model" "$(default_model_for "$provider")")
        if [ -z "$api_key" ]; then
          printf 'API key (input hidden): ' >&2
          echo_off=1
          stty -echo 2>/dev/null || true
          read -r api_key < "$tty_in" || api_key=""
          stty echo 2>/dev/null || true
          echo_off=0
          echo >&2
        fi
      fi
      [ -n "$provider" ] || provider=openai
      case "$provider" in
        openai|anthropic|groq|openrouter) ;;
        *) die "unsupported provider: $provider (use openai, anthropic, groq or openrouter)" ;;
      esac
      [ -n "$model" ] || model=$(default_model_for "$provider")
      [ -n "$api_key" ] || die "cloud mode needs an API key (APEX_BOOTSTRAP_API_KEY)"
      ;;
    *) die "APEX_INSTALL_MODE must be local or cloud" ;;
  esac

  model=$(printf '%s' "$model" | tr -d '[:space:]')
  [ -n "$model" ] || die "model name is empty"

  secret_key=$(gen SECRET_KEY rand_hex 32)
  postgres_password=$(gen POSTGRES_PASSWORD rand_hex 24)
  encryption_key=$(gen APEX_ENCRYPTION_KEY fernet_key)

  umask 077
  tmp=$(mktemp ".env.XXXXXX")
  {
    echo "# Written by scripts/install.sh. Keep this file private (mode 600)."
    kv SECRET_KEY "$secret_key"
    kv POSTGRES_PASSWORD "$postgres_password"
    kv APEX_ENCRYPTION_KEY "$encryption_key"
    kv APEX_PORT "${APEX_PORT:-3000}"
    [ -z "${APEX_BIND:-}" ] || kv APEX_BIND "$APEX_BIND"
    kv APEX_VERSION "${APEX_VERSION:-latest}"
    kv PUBLIC_BASE_URL "http://localhost:${APEX_PORT:-3000}"
    kv PORTAL_URL "http://localhost:${APEX_PORT:-3000}"
    kv APEX_BOOTSTRAP_PROVIDER "$provider"
    kv APEX_BOOTSTRAP_MODEL "$model"
    kv APEX_BOOTSTRAP_BASE_URL "$base_url"
    kv APEX_BOOTSTRAP_API_KEY "$api_key"
    [ -z "$extra" ] || echo "$extra"
  } > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" .env
  tmp=""
  echo "Wrote $install_dir/.env (mode 600)." >&2
}

compose() { docker compose -f "$COMPOSE_FILE_NAME" "$@" </dev/null; }

if [ -f .env ]; then
  echo ".env exists, keeping it." >&2
else
  if [ "$start" = 1 ] && docker volume inspect apex-release_postgres_data >/dev/null 2>&1; then
    die "a Postgres volume from an earlier install exists (apex-release_postgres_data) but there is no .env here; new secrets would not match it. Restore the old .env, or remove the volume (deletes its data): docker volume rm apex-release_postgres_data"
  fi
  write_env
fi

if [ "$start" = 0 ]; then
  echo "Skipping start (--no-start)." >&2
  exit 0
fi

compose pull
compose up -d

echo "Waiting for Apex to become healthy (the first start downloads models, this can take a few minutes)..." >&2
tries=0
until compose exec -T apex curl -fsS http://localhost:8000/health >/dev/null 2>&1; do
  tries=$((tries + 1))
  [ "$tries" -lt 150 ] || die "Apex did not become healthy; check: docker compose -f $COMPOSE_FILE_NAME logs apex"
  sleep 4
done

if grep -q "^COMPOSE_PROFILES='local'" .env; then
  echo "Waiting for the local model download (ollama-pull)..." >&2
  cid=$(compose ps -aq ollama-pull | head -n 1)
  tries=0
  state=""
  while [ -n "$cid" ]; do
    state=$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || echo gone)
    [ "$state" = running ] || [ "$state" = created ] || break
    tries=$((tries + 1))
    if [ "$tries" -ge 450 ]; then
      echo "The model is still downloading; chat works once it finishes (docker compose -f $COMPOSE_FILE_NAME logs -f ollama-pull)." >&2
      break
    fi
    sleep 4
  done
  if [ -n "$cid" ] && [ "$state" = exited ]; then
    code=$(docker inspect -f '{{.State.ExitCode}}' "$cid" 2>/dev/null || echo 1)
    [ "$code" = 0 ] || echo "warning: the model download failed (docker compose -f $COMPOSE_FILE_NAME logs ollama-pull)." >&2
  fi
fi

port=$(sed -n "s/^APEX_PORT='\\(.*\\)'\$/\\1/p" .env | tail -n 1)
echo "Apex is running: http://localhost:${port:-3000}"
echo "Register the first account there; it becomes the owner."
