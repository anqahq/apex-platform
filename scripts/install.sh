#!/bin/sh
# Apex installer: writes .env (never overwrites one), pulls the release images, starts the stack.
#   ./scripts/install.sh [--non-interactive] [--no-start] [--no-key]
#   curl -fsSL https://raw.githubusercontent.com/anqahq/apex-platform/main/scripts/install.sh | sh
#
# Non-interactive variables:
#   APEX_INSTALL_MODE       local | cloud                 (default local; cloud with --no-key)
#   APEX_LOCAL_MODEL        Ollama model                  (default qwen2.5:3b)
#   APEX_BOOTSTRAP_PROVIDER openai | anthropic | groq | openrouter   (default openai)
#   APEX_BOOTSTRAP_MODEL    cloud model                   (default per provider)
#   APEX_BOOTSTRAP_API_KEY  cloud API key (empty or --no-key: enter it in the setup wizard)
#   APEX_PROJECT            compose project name          (default apex-release)
#   APEX_SKIP_PULL=1        do not pull; use locally built/loaded images
#   APEX_INSTALL_DIR        target directory              (default: this repo, else ./apex)
#   APEX_PORT, APEX_BIND, APEX_VERSION as in docker-compose.release.yml
set -eu

RAW_BASE="https://raw.githubusercontent.com/anqahq/apex-platform/main"
COMPOSE_FILE_NAME="docker-compose.release.yml"

interactive=1
start=1
no_key=0
for arg in "$@"; do
  case "$arg" in
    --non-interactive) interactive=0 ;;
    --no-start) start=0 ;;
    --no-key) no_key=1 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

die() { echo "error: $*" >&2; exit 1; }

# --no-key: nothing from the caller's environment may reach compose as a bootstrap value.
if [ "$no_key" = 1 ]; then
  unset APEX_BOOTSTRAP_PROVIDER APEX_BOOTSTRAP_MODEL APEX_BOOTSTRAP_BASE_URL APEX_BOOTSTRAP_API_KEY
fi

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
trap 'exit 130' INT TERM HUP

default_model_for() {
  case "$1" in
    anthropic) echo claude-haiku-4-5 ;;
    groq) echo openai/gpt-oss-20b ;;
    openrouter) echo openai/gpt-4o-mini ;;
    *) echo gpt-4o-mini ;;
  esac
}

# Compose .env: single quotes keep `$` literal; a single quote inside a value cannot be escaped.
kv() { # kv NAME VALUE
  case "$2" in *"'"*) die "$1 must not contain a single quote" ;; esac
  printf "%s='%s'\n" "$1" "$2"
}

env_value() { # env_value NAME: value from .env, quoted or not (empty when absent)
  sed -n "s/^$1=//p" .env 2>/dev/null | tail -n 1 | sed "s/^'\\(.*\\)'\$/\\1/"
}

embeddings_tag() { # TEI publishes a separate arm64 CPU tag
  case "$(uname -m)" in arm64|aarch64) echo cpu-arm64-1.10 ;; *) echo cpu-1.10 ;; esac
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
      if [ "$no_key" = 1 ]; then mode=cloud; else mode=local; fi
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
      ;;
    cloud)
      provider="${APEX_BOOTSTRAP_PROVIDER:-}"
      model="${APEX_BOOTSTRAP_MODEL:-}"
      api_key="${APEX_BOOTSTRAP_API_KEY:-}"
      [ -n "$provider" ] || [ "$interactive" = 0 ] || provider=$(ask provider "Provider (openai, anthropic, groq, openrouter)" openai)
      [ -n "$provider" ] || provider=openai
      case "$provider" in
        openai|anthropic|groq|openrouter) ;;
        *) die "unsupported provider: $provider (use openai, anthropic, groq or openrouter)" ;;
      esac
      if [ "$no_key" = 1 ]; then
        api_key=""
      elif [ -z "$api_key" ] && [ "$interactive" = 1 ]; then
        printf 'API key (input hidden; press Enter to enter it in the setup wizard later): ' >&2
        echo_off=1
        stty -echo 2>/dev/null || true
        read -r api_key < "$tty_in" || api_key=""
        stty echo 2>/dev/null || true
        echo_off=0
        echo >&2
      fi
      api_key=$(printf '%s' "$api_key" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
      case "$api_key" in
        *[[:space:]]*|*"'"*) die "the API key looks malformed (it contains whitespace or a quote)" ;;
      esac
      if [ -z "$api_key" ]; then
        [ "$interactive" = 1 ] || [ "$no_key" = 1 ] || die "cloud mode needs APEX_BOOTSTRAP_API_KEY (or --no-key to enter it in the setup wizard)"
        echo "No API key: the setup wizard will ask for the model and key after you register." >&2
        provider="" model=""
      else
        [ -n "$model" ] || [ "$interactive" = 0 ] || model=$(ask model "Model" "$(default_model_for "$provider")")
        [ -n "$model" ] || model=$(default_model_for "$provider")
      fi
      ;;
    *) die "APEX_INSTALL_MODE must be local or cloud" ;;
  esac

  if [ -n "$provider" ]; then
    model=$(printf '%s' "$model" | tr -d '[:space:]')
    [ -n "$model" ] || die "model name is empty"
  fi

  [ "$mode" != local ] || extra=$(kv APEX_ALLOW_PRIVATE_MODEL_URLS true; kv COMPOSE_PROFILES local; kv APEX_LOCAL_MODEL "$model")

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
    kv APEX_PROJECT "$project"
    kv APEX_EMBEDDINGS_TAG "${APEX_EMBEDDINGS_TAG:-$(embeddings_tag)}"
    kv PUBLIC_BASE_URL "http://localhost:${APEX_PORT:-3000}"
    kv PORTAL_URL "http://localhost:${APEX_PORT:-3000}"
    if [ -n "$provider" ]; then
      kv APEX_BOOTSTRAP_PROVIDER "$provider"
      kv APEX_BOOTSTRAP_MODEL "$model"
      kv APEX_BOOTSTRAP_BASE_URL "$base_url"
      kv APEX_BOOTSTRAP_API_KEY "$api_key"
    fi
    [ -z "$extra" ] || echo "$extra"
  } > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" .env
  tmp=""
  echo "Wrote $install_dir/.env (mode 600)." >&2
}

valid_project() { case "$1" in ""|[!a-z0-9]*|*[!a-z0-9_-]*) return 1 ;; esac; }

project="${APEX_PROJECT:-}"
[ -n "$project" ] || project=$(env_value APEX_PROJECT)
[ -n "$project" ] || project=apex-release
valid_project "$project" || die "APEX_PROJECT must be lowercase letters, digits, '-' or '_' and start with a letter or digit"

compose() { docker compose -p "$project" -f "$COMPOSE_FILE_NAME" "$@" </dev/null; }

if [ -f .env ]; then
  echo ".env exists, keeping it." >&2
else
  if command -v docker >/dev/null 2>&1 && docker volume inspect "${project}_postgres_data" >/dev/null 2>&1; then
    die "a Postgres volume from an earlier install exists (${project}_postgres_data) but there is no .env here; new secrets would not match it. Restore the old .env, or stop the old containers (docker compose -p $project down) and remove the volume (deletes its data): docker volume rm ${project}_postgres_data"
  fi
  write_env
fi

# Compose prefers the process environment over .env; keep an older .env working on arm64 too.
grep -q '^APEX_EMBEDDINGS_TAG=' .env || export APEX_EMBEDDINGS_TAG="${APEX_EMBEDDINGS_TAG:-$(embeddings_tag)}"

if [ "$start" = 0 ]; then
  echo "Skipping start (--no-start)." >&2
  exit 0
fi

if [ "${APEX_SKIP_PULL:-0}" = 1 ]; then
  echo "APEX_SKIP_PULL=1: not pulling, using local images." >&2
else
  compose pull --ignore-pull-failures || echo "warning: pulling reported errors; checking the images locally." >&2
fi
for image in $(compose config --images); do
  docker image inspect "$image" >/dev/null 2>&1 || die "image $image is not available (pull failed and it is not built or loaded locally). Publish or build it, then re-run; use APEX_SKIP_PULL=1 for locally built images."
done

compose up -d

# host:port the portal is really published on (compose resolves APEX_BIND/APEX_PORT from .env
# and the environment); a wildcard bind is reached through loopback.
published_address() {
  addr=$(compose port portal 3000 2>/dev/null | head -n 1)
  [ -n "${APEX_PORT:-$(env_value APEX_PORT)}" ] || APEX_PORT=3000
  [ -n "$addr" ] || { echo "127.0.0.1:${APEX_PORT:-$(env_value APEX_PORT)}"; return; }
  addr_host="${addr%:*}"
  addr_port="${addr##*:}"
  case "$addr_host" in 0.0.0.0|::|"[::]") addr_host=127.0.0.1 ;; esac
  echo "$addr_host:$addr_port"
}

probe_ready() {
  url="http://$1/api/health/ready"
  if command -v curl >/dev/null 2>&1; then curl -fsS --noproxy '*' -o /dev/null --max-time 5 "$url" 2>/dev/null
  elif command -v wget >/dev/null 2>&1; then wget -q --no-proxy -O /dev/null -T 5 "$url" 2>/dev/null
  else compose exec -T apex curl -fsS http://localhost:8000/health/ready >/dev/null 2>&1
  fi
}

address=$(published_address)
port="${address##*:}"
echo "Waiting for Apex to become ready (the first start downloads models, this can take a few minutes)..." >&2
tries=0
until probe_ready "$address"; do
  tries=$((tries + 1))
  [ "$tries" -lt 150 ] || die "Apex did not become ready; check: docker compose -p $project -f $COMPOSE_FILE_NAME logs apex portal"
  sleep 4
done

case ",$(env_value COMPOSE_PROFILES)," in
  *,local,*)
    echo "Waiting for the local model download (ollama-pull)..." >&2
    cid=$(compose ps -aq ollama-pull | head -n 1)
    tries=0
    state=""
    while [ -n "$cid" ]; do
      state=$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || echo gone)
      [ "$state" = running ] || [ "$state" = created ] || break
      tries=$((tries + 1))
      if [ "$tries" -ge 450 ]; then
        echo "The model is still downloading; chat works once it finishes (docker compose -p $project -f $COMPOSE_FILE_NAME logs -f ollama-pull)." >&2
        break
      fi
      sleep 4
    done
    if [ -n "$cid" ] && [ "$state" = exited ]; then
      code=$(docker inspect -f '{{.State.ExitCode}}' "$cid" 2>/dev/null || echo 1)
      [ "$code" = 0 ] || echo "warning: the model download failed (docker compose -p $project -f $COMPOSE_FILE_NAME logs ollama-pull)." >&2
    fi
    ;;
esac

echo "Apex is running: http://localhost:${port}"
echo "Register the first account there; it becomes the owner."
echo "For a remote host set APEX_BIND=0.0.0.0 in .env (and PUBLIC_BASE_URL/PORTAL_URL to your address), then: docker compose -p $project -f $COMPOSE_FILE_NAME up -d"
