#!/usr/bin/env bash
set -euo pipefail

# Read-only inspection of active Open vSwitch bridges, controllers, and OpenFlow 1.3 flows.

echo "=== OVS Topology Summary (ovs-vsctl show) ==="
sudo /usr/bin/ovs-vsctl show

echo ""
echo "=== Active OVS Bridges ==="
BRIDGES="$(sudo /usr/bin/ovs-vsctl list-br)"
if [[ -z "${BRIDGES}" ]]; then
  echo "(No active OVS bridges found)"
  exit 0
fi

for BR in ${BRIDGES}; do
  echo ""
  echo "--- Bridge: ${BR} ---"
  echo "Protocols: $(sudo /usr/bin/ovs-vsctl get bridge "${BR}" protocols)"
  echo "Controller: $(sudo /usr/bin/ovs-vsctl get-controller "${BR}" || true)"
  echo "Ports: $(sudo /usr/bin/ovs-vsctl list-ports "${BR}" | tr '\n' ' ')"
  echo "OpenFlow 1.3 Flow Table:"
  sudo /usr/bin/ovs-ofctl -O OpenFlow13 dump-flows "${BR}"
done
