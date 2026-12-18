#!/usr/bin/env bash
# Run Constellation on this machine: Postgres from docker compose, the app as a host process on 127.0.0.1 (the
# claude-code harness needs the host's `claude` login), configuration in an env file outside the repository.
#
#   dev/serve.sh --install   once: create .venv, write the env file (0600, with a generated secret key and database
#                            password), install and start the systemd user unit `constellation.service`
#   dev/serve.sh             run in the foreground (this is what the unit runs)
#
# Expose it to your tailnet with: tailscale serve --bg --https=<port> http://127.0.0.1:${CONSTELLATION_PORT:-7811}
# and put that https URL in CONSTELLATION_PUBLIC_URL and its host name in CONSTELLATION_ALLOWED_HOSTS.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
ENV_FILE=${CONSTELLATION_ENV_FILE:-$HOME/.config/constellation/constellation.env}
UNIT_DIR=$HOME/.config/systemd/user

write_env_file() {
  [ -f "$ENV_FILE" ] && { echo "keeping $ENV_FILE"; return; }
  mkdir -p "$(dirname "$ENV_FILE")"
  local port=${CONSTELLATION_PORT:-7811} db_port=${CONSTELLATION_DB_PORT:-55443}
  local public=${CONSTELLATION_PUBLIC_URL:-http://127.0.0.1:$port}
  local host_name; host_name=$(python3 -c "import sys,urllib.parse as u; print(u.urlsplit(sys.argv[1]).hostname)" "$public")
  local password; password=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))")
  local key; key=$(.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  (umask 077; cat > "$ENV_FILE" <<EOF
# Constellation on this machine. Secrets live here only (mode 0600); never commit this file.
CONSTELLATION_PORT=$port
CONSTELLATION_HOST=127.0.0.1
CONSTELLATION_DB_PORT=$db_port
CONSTELLATION_DB_PASSWORD=$password
DATABASE_URL=postgresql://constellation:$password@127.0.0.1:$db_port/constellation
CONSTELLATION_SECRET_KEY=$key
CONSTELLATION_PUBLIC_URL=$public
CONSTELLATION_INTERNAL_URL=http://127.0.0.1:$port
CONSTELLATION_ALLOWED_HOSTS=$host_name,127.0.0.1,localhost
CONSTELLATION_REPOS_ROOT=${CONSTELLATION_REPOS_ROOT:-$HOME/code}
CONSTELLATION_DATA_DIR=${CONSTELLATION_DATA_DIR:-$HOME/.local/share/constellation}
CONSTELLATION_HARNESS=claude-code
EOF
  )
  echo "wrote $ENV_FILE"
}

install() {
  command -v uv >/dev/null || { echo "uv is required (https://docs.astral.sh/uv/)" >&2; exit 1; }
  [ -x .venv/bin/python ] || uv venv -q --python 3.12 .venv
  uv pip install -q --python .venv/bin/python -e .
  write_env_file
  mkdir -p "$UNIT_DIR"
  sed -e "s#@ROOT@#$ROOT#g" -e "s#@ENV_FILE@#$ENV_FILE#g" -e "s#@HOME@#$HOME#g" dev/constellation.service \
    > "$UNIT_DIR/constellation.service"
  systemctl --user daemon-reload
  systemctl --user enable --now constellation.service
  echo "constellation.service started; logs: journalctl --user -u constellation -f"
}

serve() {
  set -a; . "$ENV_FILE"; set +a
  # compose checks the whole file, so the app container's repos mount needs a value even when only db starts
  CONSTELLATION_REPOS=${CONSTELLATION_REPOS:-$CONSTELLATION_REPOS_ROOT} docker compose up -d --wait db >/dev/null
  exec .venv/bin/python -m constellation
}

case "${1:-}" in
  --install) install ;;
  "") serve ;;
  *) echo "usage: dev/serve.sh [--install]" >&2; exit 2 ;;
esac
