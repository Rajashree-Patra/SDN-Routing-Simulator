#!/usr/bin/env bash
set -euo pipefail

# Run the dynamic Mininet topology builder (Phase 4C) from a JSON file.
# Uses system Python, NOT ./venv. Live modes (verify/cli) require sudo.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <topology.json> [dry-run|verify|cli]" >&2
  exit 2
fi

TOPOLOGY_FILE="$1"
MODE="${2:-verify}"
CONTROLLER_IP="${CONTROLLER_IP:-127.0.0.1}"
CONTROLLER_PORT="${CONTROLLER_PORT:-6653}"

if [[ "${TOPOLOGY_FILE}" != /* ]]; then
  TOPOLOGY_FILE="$(pwd)/${TOPOLOGY_FILE}"
fi

cd "${PROJECT_ROOT}"

if [[ "${MODE}" == "dry-run" ]]; then
  exec /usr/bin/python3 -m integration.dynamic_mininet_runner \
    --topology "${TOPOLOGY_FILE}" \
    --controller-ip "${CONTROLLER_IP}" \
    --controller-port "${CONTROLLER_PORT}" \
    --mode dry-run
fi

if [[ "${MODE}" != "verify" && "${MODE}" != "cli" ]]; then
  echo "Usage: $0 <topology.json> [dry-run|verify|cli]" >&2
  exit 2
fi

exec sudo /usr/bin/python3 -m integration.dynamic_mininet_runner \
  --topology "${TOPOLOGY_FILE}" \
  --controller-ip "${CONTROLLER_IP}" \
  --controller-port "${CONTROLLER_PORT}" \
  --mode "${MODE}"
