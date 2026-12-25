#!/usr/bin/env bash
set -euo pipefail

# Start the system-installed OS-Ken OpenFlow 1.3 controller on 127.0.0.1:6653.
# Do NOT run this inside the project's Python virtual environment.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONTROLLER_HOST="${CONTROLLER_HOST:-127.0.0.1}"
CONTROLLER_PORT="${CONTROLLER_PORT:-6653}"
CONTROLLER_API_PORT="${OSKEN_API_PORT:-8080}"
TOKEN_FILE="${OSKEN_CONTROLLER_TOKEN_FILE:-${HOME}/.sdn_osken_controller_token}"

if ! command -v osken-manager >/dev/null 2>&1; then
  echo "Error: osken-manager not found in PATH." >&2
  exit 1
fi

if [[ -n "${OSKEN_CONTROLLER_TOKEN:-}" ]]; then
  umask 077
  printf "%s\n" "${OSKEN_CONTROLLER_TOKEN}" > "${TOKEN_FILE}"
  chmod 600 "${TOKEN_FILE}"
elif [[ ! -s "${TOKEN_FILE}" ]]; then
  umask 077
  /usr/bin/python3 -c "import secrets; print(secrets.token_urlsafe(32))" > "${TOKEN_FILE}"
  chmod 600 "${TOKEN_FILE}"
  echo "Generated local OS-Ken control token at: ${TOKEN_FILE} (mode 600)"
fi

export OSKEN_API_PORT="${CONTROLLER_API_PORT}"
export OSKEN_CONTROLLER_TOKEN_FILE="${TOKEN_FILE}"

echo "Starting OS-Ken controller on ${CONTROLLER_HOST}:${CONTROLLER_PORT} (control API: 127.0.0.1:${CONTROLLER_API_PORT})..."
exec /usr/bin/osken-manager \
  --verbose \
  --ofp-listen-host "${CONTROLLER_HOST}" \
  --ofp-tcp-listen-port "${CONTROLLER_PORT}" \
  "${PROJECT_ROOT}/controller/sdn_controller.py"
