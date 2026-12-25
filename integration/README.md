# Mininet + OS-Ken Integration (Phase 4B & 4C)

This directory contains standalone **Mininet + Open vSwitch 3.3.9** integration scripts wired to the **OS-Ken 2.8.1 OpenFlow 1.3** controller from Phase 4A.

> **Important:**
> - Mininet requires **root privileges (`sudo`)**.
> - Both Mininet and OS-Ken must run under **system Python** (`/usr/bin/python3` / `/usr/bin/osken-manager`), **not** inside `./venv`.
> - This setup is separate from the Flask/NetworkX graph simulation (`backend/`) and the React frontend (`frontend/`).
> - Flask does **not** launch Mininet automatically (avoiding unsafe root execution).

---

## Phase 4B — Minimal Topology Verification (`h1` — `s1` — `h2`)

```text
h1 (10.0.0.1/24) --- s1 (OpenFlow 1.3, dpid=0000000000000001) --- h2 (10.0.0.2/24)
                                |
                    Remote OS-Ken Controller
                         127.0.0.1:6653
```

### Terminal 1 — Start OS-Ken Controller
```bash
cd ~/SDN-Routing-Simulator
./integration/start_controller.sh
```

### Terminal 2 — Run Minimal Verification
```bash
cd ~/SDN-Routing-Simulator
./integration/start_mininet.sh verify
```

Interactive mode: `./integration/start_mininet.sh cli`
Safe cleanup: `./integration/stop_mininet.sh`

---

## Phase 4C — Dynamic Mininet Topology Builder

Builds a real Mininet + OVS OpenFlow 1.3 network directly from a saved topology JSON file (supports both `links` from `GET /api/topology` and `edges` from `POST /api/topology`).

### Files
- `dynamic_topology_builder.py` — Pure-Python validator and converter (maps `host` → `h1..hN` with `10.0.0.x/24` IPs, `switch` → `s1..sM` with unique 16-hex-char DPIDs and `OpenFlow13`, preserves links, enforces `MAX_NODES = 40`).
- `dynamic_mininet_runner.py` — CLI runner supporting `--topology <file.json>` or `--api-url http://127.0.0.1:5000/api/topology` and modes `dry-run`, `verify`, and `cli`.
- `start_dynamic_mininet.sh` — Convenience wrapper for JSON files.
- `inspect_mininet.sh` — Read-only OVS bridge, controller, port, and OpenFlow 1.3 flow-table inspector.
- `sample_topologies/three_hosts_two_switches.json` — 3 hosts, 2 switches (`links` format).
- `sample_topologies/star_two_switches.json` — 4 hosts, 2 switches (`edges` format).
- `tests/test_dynamic_builder.py` — Unit tests for validation, conversion, router rejection, 40-node support, cycle warnings, and dry-run CLI.

### Limitations & Safety Notices
- **Router nodes are NOT yet supported in live Mininet mode.** Any topology containing `"type": "router"` is rejected with a clear error rather than silently converting routers into hosts or switches.
- **Switch cycles warning:** Because the Phase 4A controller is a MAC-learning switch without STP/shortest-path loop prevention, cyclic switch topologies trigger a warning (broadcast storms may occur during ARP flooding).

### Phase 4C Commands

**Dry-run validation (no root / does not start Mininet):**
```bash
./integration/start_dynamic_mininet.sh \
  integration/sample_topologies/three_hosts_two_switches.json dry-run
```

**Live verification (with OS-Ken running in Terminal 1):**
```bash
./integration/start_dynamic_mininet.sh \
  integration/sample_topologies/three_hosts_two_switches.json verify
```

**Live verification of alternative topology (`edges` format):**
```bash
./integration/start_dynamic_mininet.sh \
  integration/sample_topologies/star_two_switches.json verify
```

**Fetch directly from a running Flask backend (Flask does NOT spawn Mininet):**
```bash
sudo /usr/bin/python3 integration/dynamic_mininet_runner.py \
  --api-url http://127.0.0.1:5000/api/topology \
  --mode cli
```

**Inspect active OVS switches, controllers, and OpenFlow 1.3 flow tables:**
```bash
./integration/inspect_mininet.sh
```

**Inside Mininet CLI:**
```text
mininet> nodes
mininet> net
mininet> links
mininet> pingall
mininet> sh ovs-vsctl show
mininet> sh ovs-ofctl -O OpenFlow13 dump-flows s1
mininet> exit
```

### Running Non-Root Unit Tests
```bash
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 -m unittest discover -s integration/tests -v
```

---

## Phase 4D — Full-Stack Live Mininet Bridge (React + Flask + Mininet + OS-Ken)

Connects the React UI and Flask backend to live Mininet via a **strictly loopback-only (`127.0.0.1:5051`), token-authenticated bridge** (`integration/mininet_service.py`). Flask remains unprivileged and never executes `sudo` or shell commands.

### Security & Lifecycle Guarantees
- **Required shared-token auth:** `start_mininet_service.sh` generates a mode-`0600` token at `~/.sdn_mininet_bridge_token` (outside the Git repo) unless `MININET_BRIDGE_TOKEN` is set. Every bridge endpoint (`/status`, `/start`, `/stop`, `/verify`) rejects missing/invalid `X-Bridge-Token` headers with HTTP `401`.
- **Loopback-only binding:** `mininet_service.py` refuses any bind host other than `127.0.0.1`, and Flask's `live_controller.py` refuses any non-loopback `MININET_BRIDGE_URL`.
- **Single-instance lock:** Concurrent `/start` calls return HTTP `409`.
- **OS-Ken independence:** Clicking **Stop Live Network** (`POST /api/live/stop`) calls `net.stop()` only and leaves the OS-Ken controller running.

### 3-Terminal Startup Workflow

**Terminal 1 — Start OS-Ken OpenFlow 1.3 Controller (system Python):**
```bash
cd ~/SDN-Routing-Simulator
./integration/start_controller.sh
```

**Terminal 2 — Start Authenticated Mininet Bridge (system Python + sudo):**
```bash
cd ~/SDN-Routing-Simulator
./integration/start_mininet_service.sh
```

**Terminal 3 — Start Flask Backend (`./venv`) & React Frontend (`frontend/`):**
```bash
cd ~/SDN-Routing-Simulator
./venv/bin/python -m backend.app
```
And in another tab for the Vite dev server:
```bash
cd ~/SDN-Routing-Simulator/frontend
npm run dev
```

### Unexpected Bridge Termination & Safe Recovery
If the Mininet bridge process is killed unexpectedly (e.g., `SIGKILL`, terminal closed, or power loss) while a live network was running, orphaned Mininet network namespaces, veth pairs, or OVS bridges (`s1`, `s2`, ...) may remain:
1. Check OVS state: `./integration/inspect_mininet.sh`
2. Clean up all orphaned Mininet/OVS interfaces and namespaces safely:
   ```bash
   ./integration/stop_mininet.sh
   ```
   *(This runs `sudo /usr/bin/mn -c` and does not stop OS-Ken.)*
3. Restart the bridge with `./integration/start_mininet_service.sh` and click **Refresh Live Status** in the UI.
