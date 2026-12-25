#!/usr/bin/env bash
set -euo pipefail

# Start the system-installed OS-Ken OpenFlow 1.3 controller on 127.0.0.1:6653.
# Do NOT run this inside the project's Python virtual environment.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONTROLLER_HOST="${CONTROLLER_HOST:-127.0.0.1}"
CONTROLLER_PORT="${CONTROLLER_PORT:-6653}"

if ! command -v osken-manager >/dev/null 2>&1; then
  echo "Error: osken-manager not found in PATH." >&2
  exit 1
fi

echo "Starting OS-Ken controller on ${CONTROLLER_HOST}:${CONTROLLER_PORT}..."
exec /usr/bin/osken-manager \
  --verbose \
  --ofp-listen-host "${CONTROLLER_HOST}" \
  --ofp-tcp-listen-port "${CONTROLLER_PORT}" \
  "${PROJECT_ROOT}/controller/sdn_controller.py"
