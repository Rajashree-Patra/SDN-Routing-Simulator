#!/usr/bin/env bash
set -euo pipefail

# Start the authenticated loopback-only Mininet bridge service (127.0.0.1:5051).
# Requires root privileges (sudo). Uses system Python, NOT ./venv.
#
# Creates a user-owned mode-0600 token file OUTSIDE the git repository if
# MININET_BRIDGE_TOKEN is not already set, so Flask and the bridge share the
# same local secret without storing secrets in the repo.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BRIDGE_PORT="${MININET_BRIDGE_PORT:-5051}"
CONTROLLER_IP="${CONTROLLER_IP:-127.0.0.1}"
CONTROLLER_PORT="${CONTROLLER_PORT:-6653}"
TOKEN_FILE="${MININET_BRIDGE_TOKEN_FILE:-${HOME}/.sdn_mininet_bridge_token}"

if [[ -n "${MININET_BRIDGE_TOKEN:-}" ]]; then
  umask 077
  printf "%s\n" "${MININET_BRIDGE_TOKEN}" > "${TOKEN_FILE}"
  chmod 600 "${TOKEN_FILE}"
elif [[ ! -s "${TOKEN_FILE}" ]]; then
  umask 077
  /usr/bin/python3 -c "import secrets; print(secrets.token_urlsafe(32))" > "${TOKEN_FILE}"
  chmod 600 "${TOKEN_FILE}"
  echo "Generated local bridge token at: ${TOKEN_FILE} (mode 600)"
fi

cd "${PROJECT_ROOT}"
echo "Starting Mininet bridge on http://127.0.0.1:${BRIDGE_PORT} (auth enabled)..."
exec sudo /usr/bin/python3 -m integration.mininet_service \
  --port "${BRIDGE_PORT}" \
  --controller-ip "${CONTROLLER_IP}" \
  --controller-port "${CONTROLLER_PORT}" \
  --token-file "${TOKEN_FILE}"
