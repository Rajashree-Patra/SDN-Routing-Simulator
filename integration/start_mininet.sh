#!/usr/bin/env bash
set -euo pipefail

# Start the minimal Phase 4B Mininet topology (h1, h2, s1) with OpenFlow 1.3.
# Requires root privileges (sudo). Uses system Python, NOT ./venv.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODE="${1:-verify}"
CONTROLLER_IP="${CONTROLLER_IP:-127.0.0.1}"
CONTROLLER_PORT="${CONTROLLER_PORT:-6653}"

if [[ "${MODE}" != "verify" && "${MODE}" != "cli" ]]; then
  echo "Usage: $0 [verify|cli]" >&2
  exit 2
fi

echo "Running Mininet Phase 4B topology (mode=${MODE}, controller=${CONTROLLER_IP}:${CONTROLLER_PORT})..."
exec sudo /usr/bin/python3 "${PROJECT_ROOT}/integration/mininet_topology.py" \
  --controller-ip "${CONTROLLER_IP}" \
  --controller-port "${CONTROLLER_PORT}" \
  --mode "${MODE}"
