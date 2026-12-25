# Interactive SDN-Based Network Topology Designer & Real-Time Routing Simulator

An interactive Software-Defined Networking (SDN) topology designer, routing simulator, and live **Mininet + Open vSwitch + OS-Ken (OpenFlow 1.3)** testbed with real-time packet/byte telemetry, dynamic failure recovery, and performance analytics.

---

## Key Capabilities

- **Interactive Topology Designer (React + `@xyflow/react`)**
  - Add up to **40** network devices with collision-aware placement and distinct device icons: **Host / PC**, **Server**, **Switch**, **Router**, and **Firewall**.
  - Drag-and-drop individual nodes, connect links with configurable positive weights, double-click links to edit costs, and inspect selected device details (including live Mininet IP/MAC/DPID/port mappings).
- **Weighted Dijkstra & Alternative Routing (Flask + NetworkX)**
  - Computes weighted Dijkstra shortest paths (`POST /api/route`) and up to 5 alternative paths (`POST /api/routes`) while preventing transit through endpoint hosts/servers.
  - Visualizes active routes with animated hop-by-hop packet markers.
- **Graph Simulation Mode vs. Live Mininet + OS-Ken Mode**
  - **Graph Simulation Mode:** Simulate link/switch failures, automatic rerouting, and event history purely in NetworkX (`is_simulated: true`, `metrics_source: "graph_simulation"`).
  - **Live Mininet + OS-Ken Mode:** Deploy **Host**, **Server**, and **Switch** topologies into real **Mininet + Open vSwitch (OpenFlow 1.3)** via an isolated, token-authenticated loopback bridge (`127.0.0.1:5051`), install bidirectional IPv4 + ARP OpenFlow 1.3 rules through **OS-Ken** (`127.0.0.1:8080`), trigger real link/switch failures with automatic Dijkstra rerouting, and measure real **ICMP ping RTT/loss** and **iperf3 TCP throughput** (`is_simulated: false`, `metrics_source: "mininet_live"`).
- **Real-Time Analytics & Performance Evaluation**
  - Session-based KPIs (availability, avg RTT, avg TCP throughput, avg reroute time, failure counts, and explicit-route packet/byte totals), SVG latency/throughput trend charts, per-switch OpenFlow counter bars, and before/after route & failure comparison tables.

---

## Architecture Overview

```text
React + Vite Frontend (127.0.0.1:5173)
        │  REST JSON
        ▼
Flask Backend (./venv, unprivileged, 127.0.0.1:5000)
  ├── Graph Engine: /api/topology, /api/route, /api/routes, /api/simulation/*, /api/metrics
  └── Live Orchestrator: /api/live/* (never invokes sudo or shell commands)
        │                                       │
        │ X-Bridge-Token (127.0.0.1:5051)       │ X-Controller-Token (127.0.0.1:8080)
        ▼                                       ▼
Mininet Bridge (sudo /usr/bin/python3)    OS-Ken OpenFlow 1.3 Controller (/usr/bin/osken-manager)
  • integration/mininet_service.py          • controller/sdn_controller.py
  • Mininet 2.3.0 + OVS 3.3.9               • OpenFlow 1.3 (TCP 6653) + loop-guarded ARP/MAC learning
  • Real ping, iperf3 & ovs-ofctl stats     • Priority 10 bidirectional path rules + reconnect replay
```

---

## Prerequisites

- **OS:** Ubuntu 24.04 (or Linux with Mininet + Open vSwitch)
- **System Packages:** `mininet` (`2.3.0`), `openvswitch-switch` (`3.3.9`), `os-ken` (`2.8.1`), `iperf3`, Python `3.12`
- **Project Virtual Environment (`./venv`):** Python packages listed in `backend/requirements.txt` (`Flask`, `Flask-Cors`, `Flask-SocketIO`, `networkx`)
- **Frontend:** Node.js `v22+` and `npm`

---

## Running the Full Stack (3-Terminal Workflow)

1. **Terminal 1 — Start the OS-Ken OpenFlow 1.3 Controller (system Python):**
   ```bash
   cd ~/SDN-Routing-Simulator
   ./integration/start_controller.sh
   ```

2. **Terminal 2 — Start the Authenticated Mininet Bridge (system Python + `sudo`):**
   ```bash
   cd ~/SDN-Routing-Simulator
   ./integration/start_mininet_service.sh
   ```

3. **Terminal 3 — Start the Flask Backend (`./venv`) and React Frontend:**
   ```bash
   cd ~/SDN-Routing-Simulator
   ./venv/bin/python -m backend.app
   ```
   In another tab:
   ```bash
   cd ~/SDN-Routing-Simulator/frontend
   npm run dev
   ```

Open `http://127.0.0.1:5173/` in your browser.

---

## Automated Tests & Checks

```bash
# Flask backend unit & API tests
PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m unittest discover -s backend/tests -v

# OS-Ken controller unit tests (system Python)
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s controller/tests -v

# Mininet builder & bridge integration tests (system Python)
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s integration/tests -v

# Frontend lint & production build
npm --prefix frontend run lint
npm --prefix frontend run build
```

---

## Known Limitations

- **Router and Firewall nodes** (`type: "router"`, `type: "firewall"`) are supported in the topology designer and **Graph Simulation Mode**, but are **explicitly rejected** in **Live Mininet Mode** (live L3 routing and stateful firewalling are not implemented).
- **Out-of-band shell failures:** Triggering `ovs-vsctl` or `ip link set down` directly from a shell logs `EventOFPPortStatus` inside OS-Ken, while automatic live rerouting is triggered through the application's `/api/live/fail-link` and `/api/live/fail-switch` endpoints.
- **Unconfigured link bandwidth:** Mininet `TCLink` interfaces without explicit rate limits operate at local kernel memory-bus speeds during `iperf3` tests.
- **In-memory state:** Topologies and analytics sessions are stored in memory for the current session.

---

## Safe Mininet / OVS Recovery

If the Mininet bridge exits unexpectedly, clean up any leftover OVS bridges or network namespaces with:

```bash
./integration/inspect_mininet.sh   # inspect active OVS bridges & flows
./integration/stop_mininet.sh      # runs sudo mn -c safely
```
