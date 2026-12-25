# OS-Ken OpenFlow 1.3 Controller (Phase 4A)

This directory contains a standalone **OS-Ken** SDN controller that communicates with Open vSwitch using **OpenFlow 1.3**.

> **Important:**
> - Run this controller with the **system-installed `osken-manager`** (`/usr/bin/osken-manager`, Python 3.12 + OS-Ken 2.8.1). Do **not** run it inside `./venv`.
> - This controller is separate from the Flask/NetworkX graph simulation in `backend/` and the React visualization in `frontend/`.
> - **Mininet integration is not implemented yet** (planned for Phase 4B). Controller startup alone does **not** prove live packet forwarding works.

## Files

- `sdn_controller.py` — `SDNLearningSwitchController` (OpenFlow 1.3 app with switch tracking, table-miss installation, MAC learning, flow installation, safe flooding of unknown destinations, LLDP filtering, and disconnect cleanup).
- `tests/test_sdn_controller.py` — Unit tests for controller event handlers using `/usr/bin/python3` and mocked OpenFlow datapath/messages.

## Starting the Controller

From the project root (`~/SDN-Routing-Simulator`):

```bash
osken-manager --verbose controller/sdn_controller.py
```

By default, OS-Ken listens for OpenFlow connections on TCP port `6653` (and `6633` on older setups depending on system flags). To specify a bind address and port explicitly:

```bash
osken-manager --verbose --ofp-tcp-listen-port 6653 controller/sdn_controller.py
```

Stop the controller with `Ctrl+C`.

## Running Syntax Checks & Unit Tests

Use system Python (`/usr/bin/python3`), **not** `./venv/bin/python`:

```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m py_compile controller/sdn_controller.py
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s controller/tests -v
```

## Expected Logs

When running with OpenFlow 1.3 switches:
- **Startup:** `SDNLearningSwitchController started (OpenFlow 1.3 / version=4)`
- **Switch connect:** `Switch connected: dpid=<hex> (total connected switches=<n>)`
- **Table-miss flow:** `Flow installed on switch dpid=<hex> (priority=0, ...)`
- **Packet-in:** `Packet-in on switch dpid=<hex>: in_port=<p> src=<mac> dst=<mac> ...`
- **MAC learned:** `Learned MAC on switch dpid=<hex>: <mac> -> port <p>`
- **Unknown destination:** `Unknown destination MAC <mac> on switch dpid=<hex>; flooding packet`
- **Unicast flow install:** `Flow installed on switch dpid=<hex> (priority=1, idle_timeout=60, ...)`
- **Switch disconnect:** `Switch disconnected: dpid=<hex> (total connected switches=<n>)`

## Next Steps (Phase 4B)

Live switch connection and end-to-end packet forwarding verification with **Mininet + Open vSwitch 3.3.9** will be added in Phase 4B.
