#!/usr/bin/env python3
"""Authenticated loopback-only Mininet control bridge (Phase 4D-1).

Runs as a dedicated privileged process started explicitly by the user:
    ./integration/start_mininet_service.sh

Security properties:
  - Strictly bound to 127.0.0.1 (refuses non-loopback bind addresses).
  - Requires a shared secret token (X-Bridge-Token) on every endpoint using
    constant-time comparison; refuses to start without a non-empty token.
  - Exposes ONLY allowlisted actions: GET /status, POST /start, POST /stop,
    POST /verify.
  - Never invokes shell=True or accepts arbitrary commands/file paths.
  - Single-instance lock prevents multiple simultaneous Mininet networks.
  - Stopping the network calls net.stop() only and NEVER stops OS-Ken.
"""

import argparse
import atexit
from datetime import datetime, timezone
import fcntl
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time

PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from integration.dynamic_topology_builder import (
    DEFAULT_CONTROLLER_IP,
    DEFAULT_CONTROLLER_PORT,
    build_mininet_spec,
)

DEFAULT_BRIDGE_HOST = "127.0.0.1"
DEFAULT_BRIDGE_PORT = 5051
ALLOWED_BIND_HOSTS = {"127.0.0.1"}
TOKEN_HEADER = "X-Bridge-Token"
TOKEN_ENV_VAR = "MININET_BRIDGE_TOKEN"
TOKEN_FILE_ENV_VAR = "MININET_BRIDGE_TOKEN_FILE"
MAX_BODY_BYTES = 131072  # 128 KiB

logger = logging.getLogger("sdn_mininet_bridge")


def load_bridge_token(token_arg=None, token_file=None):
    """Load the required shared secret token from arg, env var, or token file."""
    if token_arg and token_arg.strip():
        return token_arg.strip()

    env_token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    if env_token:
        return env_token

    file_path = token_file or os.environ.get(TOKEN_FILE_ENV_VAR, "").strip()
    if file_path:
        path = Path(file_path).expanduser()
        if not path.is_file():
            raise ValueError(f"Bridge token file not found: {path}")
        content = path.read_text(encoding="utf-8").strip()
        if not content:
            raise ValueError(f"Bridge token file is empty: {path}")
        return content

    raise ValueError(
        f"Bridge authentication token is required. Set {TOKEN_ENV_VAR}, "
        f"{TOKEN_FILE_ENV_VAR}, or pass --token-file."
    )


def _check_tcp_reachable(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _utc_now():
    return datetime.now(timezone.utc).isoformat()


def _run_cmd(cmd):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )


def _is_switch_connected(ovs_show_output, switch_name):
    in_bridge = False
    for line in ovs_show_output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Bridge "):
            target = stripped.split("Bridge ", 1)[1].strip().strip('"')
            in_bridge = target == switch_name
        elif in_bridge and "is_connected: true" in stripped:
            return True
    return False


def _default_ofport_map():
    """Query Open vSwitch for actual interface -> ofport numbers."""
    result = _run_cmd(
        ["ovs-vsctl", "--format=json", "--columns=name,ofport", "list", "Interface"]
    )
    if result.returncode != 0:
        raise ValueError(
            f"Failed to query OVS interface port numbers: {result.stderr.strip()}"
        )

    try:
        parsed = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON from ovs-vsctl list Interface: {exc}") from exc

    headings = parsed.get("headings", [])
    rows = parsed.get("data", [])
    if "name" not in headings or "ofport" not in headings:
        raise ValueError("Unexpected ovs-vsctl Interface output columns")

    name_idx = headings.index("name")
    ofport_idx = headings.index("ofport")
    mapping = {}
    for row in rows:
        if len(row) <= max(name_idx, ofport_idx):
            continue
        intf_name = row[name_idx]
        ofport_val = row[ofport_idx]
        if (
            isinstance(intf_name, str)
            and isinstance(ofport_val, int)
            and not isinstance(ofport_val, bool)
            and ofport_val > 0
        ):
            mapping[intf_name] = ofport_val
    return mapping


def introspect_network(net, spec, ofport_map=None):
    """Extract exact host and inter-switch OVS port mappings from a live Mininet net.

    Returns:
        {
            "hosts": [
                {
                    "id", "mn_name", "label", "ip", "mac",
                    "switch_id", "switch_mn_name", "switch_dpid",
                    "switch_port", "host_intf", "switch_intf"
                }, ...
            ],
            "inter_switch_links": [
                {
                    "source_id", "target_id",
                    "source_mn_name", "target_mn_name",
                    "source_dpid", "target_dpid",
                    "source_port", "target_port",
                    "source_intf", "target_intf",
                    "weight"
                }, ...
            ],
        }
    """
    if net is None or not hasattr(net, "hosts") or not hasattr(net, "links"):
        raise ValueError("Invalid Mininet network object for port introspection")

    ports_by_intf = ofport_map if ofport_map is not None else _default_ofport_map()

    switches_by_mn = {sw["mn_name"]: sw for sw in spec.get("switches", [])}
    hosts_by_mn = {h["mn_name"]: h for h in spec.get("hosts", [])}
    link_weights = {
        frozenset((link["source"], link["target"])): link.get("weight", 1)
        for link in spec.get("links", [])
    }

    live_host_info = {}
    for mn_host in net.hosts:
        ip_addr = mn_host.IP() if callable(getattr(mn_host, "IP", None)) else None
        mac_addr = mn_host.MAC() if callable(getattr(mn_host, "MAC", None)) else None
        live_host_info[mn_host.name] = {
            "ip": ip_addr,
            "mac": mac_addr,
        }

    host_attachments = {}
    inter_switch_links = []

    for link in net.links:
        intf1 = getattr(link, "intf1", None)
        intf2 = getattr(link, "intf2", None)
        node1 = getattr(intf1, "node", None)
        node2 = getattr(intf2, "node", None)
        if not intf1 or not intf2 or not node1 or not node2:
            raise ValueError("Mininet link is missing interface or node metadata")

        n1 = node1.name
        n2 = node2.name

        if n1 in switches_by_mn and n2 in switches_by_mn:
            p1 = ports_by_intf.get(intf1.name)
            p2 = ports_by_intf.get(intf2.name)
            if not isinstance(p1, int) or p1 <= 0 or not isinstance(p2, int) or p2 <= 0:
                raise ValueError(
                    f"Missing valid OVS ofport for inter-switch link "
                    f"{intf1.name} <-> {intf2.name}"
                )
            sw1 = switches_by_mn[n1]
            sw2 = switches_by_mn[n2]
            inter_switch_links.append({
                "source_id": sw1["id"],
                "target_id": sw2["id"],
                "source_mn_name": sw1["mn_name"],
                "target_mn_name": sw2["mn_name"],
                "source_dpid": sw1["dpid"],
                "target_dpid": sw2["dpid"],
                "source_port": p1,
                "target_port": p2,
                "source_intf": intf1.name,
                "target_intf": intf2.name,
                "weight": link_weights.get(frozenset((n1, n2)), 1),
            })
        elif (n1 in hosts_by_mn and n2 in switches_by_mn) or (
            n2 in hosts_by_mn and n1 in switches_by_mn
        ):
            if n1 in hosts_by_mn:
                host_mn, host_intf = n1, intf1.name
                sw_mn, sw_intf = n2, intf2.name
            else:
                host_mn, host_intf = n2, intf2.name
                sw_mn, sw_intf = n1, intf1.name

            sw_port = ports_by_intf.get(sw_intf)
            if not isinstance(sw_port, int) or sw_port <= 0:
                raise ValueError(
                    f"Missing valid OVS ofport for switch interface '{sw_intf}' "
                    f"(connected to host '{host_mn}')"
                )
            sw = switches_by_mn[sw_mn]
            host_attachments[host_mn] = {
                "switch_id": sw["id"],
                "switch_mn_name": sw["mn_name"],
                "switch_dpid": sw["dpid"],
                "switch_port": sw_port,
                "host_intf": host_intf,
                "switch_intf": sw_intf,
            }

    enriched_hosts = []
    for host_spec in spec.get("hosts", []):
        mn_name = host_spec["mn_name"]
        runtime = live_host_info.get(mn_name, {})
        attachment = host_attachments.get(mn_name)

        ip_val = runtime.get("ip") or host_spec["ip"].split("/")[0]
        mac_val = runtime.get("mac")
        if not mac_val:
            raise ValueError(f"Could not determine MAC address for host '{mn_name}'")

        enriched_hosts.append({
            "id": host_spec["id"],
            "mn_name": mn_name,
            "node_type": host_spec.get("node_type", "host"),
            "label": host_spec["label"],
            "ip": ip_val,
            "cidr": host_spec["ip"],
            "mac": mac_val,
            "status": host_spec.get("status", "up"),
            "switch_id": attachment["switch_id"] if attachment else None,
            "switch_mn_name": attachment["switch_mn_name"] if attachment else None,
            "switch_dpid": attachment["switch_dpid"] if attachment else None,
            "switch_port": attachment["switch_port"] if attachment else None,
            "host_intf": attachment["host_intf"] if attachment else None,
            "switch_intf": attachment["switch_intf"] if attachment else None,
        })

    return {
        "hosts": enriched_hosts,
        "inter_switch_links": inter_switch_links,
    }


def parse_ping_metrics(ping_output):
    """Parse packet loss (%) and RTT min/avg/max (ms) from Linux ping output."""
    loss_match = re.search(r"(\d+(?:\.\d+)?)%\s+packet loss", ping_output)
    packet_loss = float(loss_match.group(1)) if loss_match else None

    rtt_match = re.search(
        r"rtt\s+min/avg/max(?:/mdev)?\s*=\s*"
        r"(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)",
        ping_output,
    )
    if rtt_match:
        rtt_min = float(rtt_match.group(1))
        rtt_avg = float(rtt_match.group(2))
        rtt_max = float(rtt_match.group(3))
    else:
        rtt_min = rtt_avg = rtt_max = None

    return {
        "packet_loss_percent": packet_loss,
        "rtt_min_ms": rtt_min,
        "rtt_avg_ms": rtt_avg,
        "rtt_max_ms": rtt_max,
    }


def parse_ovs_dump_flows(dump_output):
    """Parse ovs-ofctl -O OpenFlow13 dump-flows output into structured entries."""
    flows = []
    for raw_line in dump_output.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("OFPST_FLOW") or line.startswith("NXST_FLOW"):
            continue

        pkt_match = re.search(r"n_packets=(\d+)", line)
        byte_match = re.search(r"n_bytes=(\d+)", line)
        prio_match = re.search(r"priority=(\d+)", line)
        actions_match = re.search(r"actions=(.+)$", line)

        flows.append({
            "priority": int(prio_match.group(1)) if prio_match else 0,
            "n_packets": int(pkt_match.group(1)) if pkt_match else 0,
            "n_bytes": int(byte_match.group(1)) if byte_match else 0,
            "actions": actions_match.group(1).strip() if actions_match else "",
            "raw": line,
        })
    return flows


def parse_iperf3_json(raw_output):
    """Parse JSON output from `iperf3 -J` into real throughput metrics."""
    try:
        data = json.loads(raw_output)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON from iperf3: {exc}") from exc

    if isinstance(data, dict) and data.get("error"):
        raise ValueError(f"iperf3 error: {data['error']}")

    end = data.get("end", {}) if isinstance(data, dict) else {}
    sum_sent = end.get("sum_sent") or {}
    sum_received = end.get("sum_received") or {}

    bits_per_second = sum_received.get("bits_per_second")
    if bits_per_second is None:
        bits_per_second = sum_sent.get("bits_per_second")

    if bits_per_second is None:
        raise ValueError("iperf3 output did not contain throughput statistics")

    return {
        "throughput_mbps": round(float(bits_per_second) / 1_000_000.0, 2),
        "bits_per_second": round(float(bits_per_second), 2),
        "bytes_sent": int(sum_sent.get("bytes", 0)),
        "bytes_received": int(sum_received.get("bytes", 0)),
        "retransmits": sum_sent.get("retransmits"),
        "duration_seconds": round(float(sum_received.get("seconds", sum_sent.get("seconds", 0.0))), 3),
        "measurement_method": "iperf3_tcp",
    }


def _default_switch_flow_collector(switches):
    """Query actual OpenFlow 1.3 flow packet/byte counts from OVS."""
    counters = []
    for sw in switches:
        sw_name = sw["mn_name"]
        res = _run_cmd(["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", sw_name])
        if res.returncode != 0:
            counters.append({
                "id": sw["id"],
                "mn_name": sw_name,
                "dpid": sw["dpid"],
                "error": res.stderr.strip() or "ovs-ofctl dump-flows failed",
                "explicit_route_packets": 0,
                "explicit_route_bytes": 0,
                "flows": [],
            })
            continue

        parsed = parse_ovs_dump_flows(res.stdout)
        explicit_flows = [f for f in parsed if f["priority"] >= 10]
        counters.append({
            "id": sw["id"],
            "mn_name": sw_name,
            "dpid": sw["dpid"],
            "explicit_route_packets": sum(f["n_packets"] for f in explicit_flows),
            "explicit_route_bytes": sum(f["n_bytes"] for f in explicit_flows),
            "flows": parsed,
        })
    return counters


def _default_topology_inspector(net, spec):
    return introspect_network(net, spec)


def _default_ovs_controller_toggler(switch_mn_name, action, controller_ip, controller_port):
    """Disconnect or reconnect an OVS bridge from/to its remote OpenFlow controller."""
    if action == "disconnect":
        res = _run_cmd(["ovs-vsctl", "del-controller", switch_mn_name])
    elif action == "connect":
        res = _run_cmd([
            "ovs-vsctl",
            "set-controller",
            switch_mn_name,
            f"tcp:{controller_ip}:{controller_port}",
        ])
    else:
        raise ValueError(f"Unsupported OVS controller action: {action}")

    if res.returncode != 0:
        raise RuntimeError(
            f"ovs-vsctl {action} failed for {switch_mn_name}: {res.stderr.strip()}"
        )


def _default_network_factory(spec):
    """Build and start a real Mininet network from a validated spec."""
    from mininet.link import TCLink
    from mininet.log import setLogLevel
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
    from mininet.topo import Topo

    setLogLevel("info")

    class BridgeSDNTopo(Topo):
        def build(self):
            for sw in spec["switches"]:
                self.addSwitch(
                    sw["mn_name"],
                    dpid=sw["dpid"],
                    protocols=sw["protocols"],
                )
            for host in spec["hosts"]:
                self.addHost(host["mn_name"], ip=host["ip"])
            for link in spec["links"]:
                self.addLink(link["source"], link["target"])

    controller = RemoteController(
        spec["controller"]["name"],
        ip=spec["controller"]["ip"],
        port=spec["controller"]["port"],
    )
    net = Mininet(
        topo=BridgeSDNTopo(),
        switch=OVSSwitch,
        controller=controller,
        link=TCLink,
        autoSetMacs=True,
    )
    net.start()
    return net


def _default_wait_switches(switches, timeout=15):
    if not switches:
        return []
    pending = {sw["mn_name"] for sw in switches}
    connected = []
    deadline = time.time() + timeout

    while time.time() < deadline and pending:
        show_text = _run_cmd(["ovs-vsctl", "show"]).stdout
        for sw_name in list(pending):
            if _is_switch_connected(show_text, sw_name):
                connected.append(sw_name)
                pending.discard(sw_name)
        if pending:
            time.sleep(0.5)

    return sorted(connected)


class BridgeError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class MininetBridgeManager:
    """Thread-safe single-instance lifecycle manager for live Mininet networks."""

    def __init__(
        self,
        controller_ip=DEFAULT_CONTROLLER_IP,
        controller_port=DEFAULT_CONTROLLER_PORT,
        network_factory=_default_network_factory,
        controller_checker=_check_tcp_reachable,
        switch_waiter=_default_wait_switches,
        topology_inspector=_default_topology_inspector,
        flow_collector=_default_switch_flow_collector,
        ovs_controller_toggler=_default_ovs_controller_toggler,
    ):
        self.controller_ip = controller_ip
        self.controller_port = controller_port
        self._network_factory = network_factory
        self._controller_checker = controller_checker
        self._switch_waiter = switch_waiter
        self._topology_inspector = topology_inspector
        self._flow_collector = flow_collector
        self._ovs_controller_toggler = ovs_controller_toggler

        self._lock = threading.RLock()
        self._net = None
        self._state = "idle"  # idle | starting | running | stopping | error
        self._active_spec = None
        self._live_topology = None
        self._connected_switches = []
        self._failed_links = set()  # set of frozenset((id_a, id_b))
        self._failed_switches = set()  # set of switch_id
        self._started_at = None
        self._started_monotonic = None
        self._last_error = None
        self._last_verify = None

    def get_status(self):
        with self._lock:
            uptime = None
            if self._started_monotonic is not None and self._state == "running":
                uptime = round(time.monotonic() - self._started_monotonic, 2)

            spec = self._active_spec
            live = self._live_topology
            hosts = list(live["hosts"]) if live else (list(spec["hosts"]) if spec else [])
            inter_switch_links = []
            if live:
                for isl in live["inter_switch_links"]:
                    pair = frozenset((isl["source_id"], isl["target_id"]))
                    link_down = (
                        pair in self._failed_links
                        or isl["source_id"] in self._failed_switches
                        or isl["target_id"] in self._failed_switches
                    )
                    inter_switch_links.append({
                        **isl,
                        "status": "down" if link_down else "up",
                    })

            switches = []
            if spec:
                for sw in spec["switches"]:
                    switches.append({
                        **sw,
                        "status": "down" if sw["id"] in self._failed_switches else "up",
                    })

            failed_links = [
                {"source": sorted(pair)[0], "target": sorted(pair)[1]}
                for pair in sorted(self._failed_links, key=lambda p: tuple(sorted(p)))
            ]
            failed_switches = sorted(self._failed_switches)
            state_snapshot = self._state
            running_snapshot = self._state == "running" and self._net is not None
            started_at_snapshot = self._started_at
            link_count_snapshot = len(spec["links"]) if spec else 0
            connected_snapshot = list(self._connected_switches)
            warnings_snapshot = list(spec["warnings"]) if spec else []
            last_error_snapshot = self._last_error
            last_verify_snapshot = dict(self._last_verify) if self._last_verify else None

        reachable = self._controller_checker(self.controller_ip, self.controller_port)
        return {
            "available": True,
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "state": state_snapshot,
            "running": running_snapshot,
            "controller": {
                "ip": self.controller_ip,
                "port": self.controller_port,
                "reachable": reachable,
            },
            "started_at": started_at_snapshot,
            "uptime_seconds": uptime,
            "host_count": len(hosts),
            "switch_count": len(switches),
            "link_count": link_count_snapshot,
            "hosts": hosts,
            "switches": switches,
            "inter_switch_links": inter_switch_links,
            "failed_links": failed_links,
            "failed_switches": failed_switches,
            "connected_switches": connected_snapshot,
            "warnings": warnings_snapshot,
            "last_error": last_error_snapshot,
            "last_verify": last_verify_snapshot,
        }

    def start(self, topology_data):
        spec = build_mininet_spec(
            topology_data,
            controller_ip=self.controller_ip,
            controller_port=self.controller_port,
        )

        with self._lock:
            if self._state in {"starting", "running", "stopping"} or self._net is not None:
                raise BridgeError(
                    "A live Mininet network is already active or transitioning. "
                    "Stop the current network before starting another.",
                    status_code=409,
                )

            if not self._controller_checker(self.controller_ip, self.controller_port):
                raise BridgeError(
                    f"OS-Ken controller is not reachable at "
                    f"{self.controller_ip}:{self.controller_port}. "
                    "Start it with ./integration/start_controller.sh first.",
                    status_code=503,
                )

            self._state = "starting"
            self._last_error = None
            self._last_verify = None
            self._connected_switches = []
            self._failed_links = set()
            self._failed_switches = set()

        net = None
        try:
            logger.info(
                "Starting live Mininet network: %d hosts, %d switches, %d links",
                len(spec["hosts"]),
                len(spec["switches"]),
                len(spec["links"]),
            )
            net = self._network_factory(spec)
            connected = self._switch_waiter(spec["switches"], timeout=15)
            live_topology = self._topology_inspector(net, spec)
        except Exception as exc:
            logger.exception("Failed to start live Mininet network")
            if net is not None:
                try:
                    net.stop()
                except Exception:
                    logger.exception("Failed to clean up Mininet after startup error")
            with self._lock:
                self._net = None
                self._active_spec = None
                self._live_topology = None
                self._state = "error"
                self._last_error = str(exc)
            raise BridgeError(f"Failed to start Mininet network: {exc}", status_code=500) from exc

        with self._lock:
            self._net = net
            self._active_spec = spec
            self._live_topology = live_topology
            self._connected_switches = connected
            self._started_at = _utc_now()
            self._started_monotonic = time.monotonic()
            self._state = "running"

        return self.get_status()

    def stop(self):
        already_idle = False
        net = None
        with self._lock:
            if self._state == "idle" and self._net is None:
                already_idle = True
            elif self._state == "stopping":
                raise BridgeError("Mininet network is already stopping.", status_code=409)
            else:
                net = self._net
                self._state = "stopping"

        if already_idle:
            return self.get_status()

        error = None
        if net is not None:
            try:
                logger.info("Stopping live Mininet network (OS-Ken remains running)...")
                net.stop()
            except Exception as exc:
                logger.exception("Error while stopping Mininet network")
                error = str(exc)

        with self._lock:
            self._net = None
            self._active_spec = None
            self._live_topology = None
            self._connected_switches = []
            self._failed_links = set()
            self._failed_switches = set()
            self._started_at = None
            self._started_monotonic = None
            self._last_verify = None
            if error:
                self._state = "error"
                self._last_error = error
            else:
                self._state = "idle"
                self._last_error = None

        if error:
            raise BridgeError(f"Error stopping Mininet network: {error}", status_code=500)
        return self.get_status()

    def verify(self):
        with self._lock:
            if self._state != "running" or self._net is None or self._active_spec is None:
                raise BridgeError(
                    "No live Mininet network is running.",
                    status_code=409,
                )
            net = self._net
            host_count = len(self._active_spec["hosts"])

        if host_count < 2:
            result = {
                "timestamp": _utc_now(),
                "is_simulated": False,
                "metrics_source": "mininet_live",
                "host_count": host_count,
                "packet_loss_percent": None,
                "passed": True,
                "message": "Fewer than 2 hosts present; pingAll skipped.",
            }
        else:
            logger.info("Running live net.pingAll() across %d hosts...", host_count)
            try:
                loss = float(net.pingAll(timeout="2"))
            except Exception as exc:
                logger.exception("Live pingAll failed")
                raise BridgeError(f"Live ping verification failed: {exc}", status_code=500) from exc

            result = {
                "timestamp": _utc_now(),
                "is_simulated": False,
                "metrics_source": "mininet_live",
                "host_count": host_count,
                "packet_loss_percent": loss,
                "passed": loss == 0.0,
                "message": (
                    "Live pingAll passed with 0.0% packet loss."
                    if loss == 0.0
                    else f"Live pingAll detected {loss:.1f}% packet loss."
                ),
            }

        with self._lock:
            self._last_verify = result

        return result

    def ping_pair(self, source_id, destination_id, count=4):
        """Run a real ping between two Mininet hosts and collect OVS flow counters."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("'source_id' is required")
        if not isinstance(destination_id, str) or not destination_id.strip():
            raise ValueError("'destination_id' is required")
        if source_id == destination_id:
            raise ValueError("Source and destination hosts must be different")
        if isinstance(count, bool) or not isinstance(count, int) or not (1 <= count <= 20):
            raise ValueError("'count' must be an integer between 1 and 20")

        with self._lock:
            if (
                self._state != "running"
                or self._net is None
                or self._active_spec is None
                or self._live_topology is None
            ):
                raise BridgeError("No live Mininet network is running.", status_code=409)

            hosts_by_id = {h["id"]: h for h in self._live_topology["hosts"]}
            src_info = hosts_by_id.get(source_id)
            dst_info = hosts_by_id.get(destination_id)
            if src_info is None or dst_info is None:
                raise ValueError(
                    f"Both '{source_id}' and '{destination_id}' must be active Mininet hosts"
                )

            net = self._net
            switches = list(self._active_spec["switches"])

        src_host = net.get(src_info["mn_name"])
        if src_host is None:
            raise BridgeError(
                f"Mininet host '{src_info['mn_name']}' not found",
                status_code=500,
            )

        dst_ip = dst_info["ip"]
        logger.info(
            "Running live ping: %s (%s) -> %s (%s), count=%d",
            src_info["mn_name"],
            src_info["ip"],
            dst_info["mn_name"],
            dst_ip,
            count,
        )
        raw_output = src_host.cmd(f"ping -c {count} -W 2 {dst_ip}")
        parsed = parse_ping_metrics(raw_output)
        switch_counters = self._flow_collector(switches)

        loss = parsed["packet_loss_percent"]
        passed = loss is not None and loss == 0.0
        result = {
            "timestamp": _utc_now(),
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "source_id": source_id,
            "destination_id": destination_id,
            "source_mn_name": src_info["mn_name"],
            "destination_mn_name": dst_info["mn_name"],
            "source_ip": src_info["ip"],
            "destination_ip": dst_ip,
            "count": count,
            "passed": passed,
            **parsed,
            "switch_flow_counters": switch_counters,
            "raw_output": raw_output.strip(),
            "message": (
                f"Live ping {src_info['mn_name']} -> {dst_info['mn_name']} passed "
                f"(0.0% loss, avg RTT {parsed['rtt_avg_ms']} ms)."
                if passed
                else f"Live ping {src_info['mn_name']} -> {dst_info['mn_name']} "
                f"failed ({loss}% loss)."
            ),
        }

        with self._lock:
            self._last_verify = result

        return result

    def get_telemetry(self):
        """Return real-time Mininet status and actual OVS flow packet/byte counters."""
        status = self.get_status()
        if not status["running"]:
            return {
                "timestamp": _utc_now(),
                "is_simulated": False,
                "metrics_source": "mininet_live",
                "measurement_method": "ovs_ofctl_dump_flows",
                "running": False,
                "counters_available": False,
                "switch_flow_counters": [],
                "total_explicit_packets": 0,
                "total_explicit_bytes": 0,
                "total_packets": 0,
                "total_bytes": 0,
                "status": status,
            }

        with self._lock:
            switches = list(self._active_spec["switches"]) if self._active_spec else []
            failed_switches = set(self._failed_switches)

        active_switches = [sw for sw in switches if sw["id"] not in failed_switches]
        counters = self._flow_collector(active_switches)

        total_explicit_packets = 0
        total_explicit_bytes = 0
        total_packets = 0
        total_bytes = 0
        for sw in counters:
            total_explicit_packets += sw.get("explicit_route_packets", 0)
            total_explicit_bytes += sw.get("explicit_route_bytes", 0)
            for flow in sw.get("flows", []):
                total_packets += flow.get("n_packets", 0)
                total_bytes += flow.get("n_bytes", 0)

        return {
            "timestamp": _utc_now(),
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "measurement_method": "ovs_ofctl_dump_flows",
            "running": True,
            "counters_available": True,
            "switch_flow_counters": counters,
            "total_explicit_packets": total_explicit_packets,
            "total_explicit_bytes": total_explicit_bytes,
            "total_packets": total_packets,
            "total_bytes": total_bytes,
            "status": status,
        }

    def measure_throughput(self, source_id, destination_id, duration=3):
        """Measure real TCP throughput between two Mininet hosts using iperf3."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("'source_id' is required")
        if not isinstance(destination_id, str) or not destination_id.strip():
            raise ValueError("'destination_id' is required")
        if source_id == destination_id:
            raise ValueError("Source and destination hosts must be different")
        if (
            isinstance(duration, bool)
            or not isinstance(duration, int)
            or not (1 <= duration <= 10)
        ):
            raise ValueError("'duration' must be an integer between 1 and 10 seconds")

        with self._lock:
            if (
                self._state != "running"
                or self._net is None
                or self._active_spec is None
                or self._live_topology is None
            ):
                raise BridgeError("No live Mininet network is running.", status_code=409)

            hosts_by_id = {h["id"]: h for h in self._live_topology["hosts"]}
            src_info = hosts_by_id.get(source_id)
            dst_info = hosts_by_id.get(destination_id)
            if src_info is None or dst_info is None:
                raise ValueError(
                    f"Both '{source_id}' and '{destination_id}' must be active Mininet hosts"
                )

            net = self._net
            switches = list(self._active_spec["switches"])

        src_host = net.get(src_info["mn_name"])
        dst_host = net.get(dst_info["mn_name"])
        if src_host is None or dst_host is None:
            raise BridgeError("Could not locate Mininet host objects for iperf3", status_code=500)

        dst_ip = dst_info["ip"]
        logger.info(
            "Running live iperf3 TCP test: %s (%s) -> %s (%s), duration=%ds",
            src_info["mn_name"],
            src_info["ip"],
            dst_info["mn_name"],
            dst_ip,
            duration,
        )

        server_proc = None
        try:
            server_proc = dst_host.popen(
                ["iperf3", "-s", "-1", "-p", "5201"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.35)
            raw_client = src_host.cmd(
                f"iperf3 -c {dst_ip} -p 5201 -t {duration} -J"
            )
        except Exception as exc:
            raise BridgeError(f"Failed to execute iperf3: {exc}", status_code=500) from exc
        finally:
            if server_proc is not None:
                try:
                    server_proc.terminate()
                    server_proc.wait(timeout=2)
                except Exception:
                    try:
                        server_proc.kill()
                    except Exception:
                        pass

        metrics = parse_iperf3_json(raw_client)
        counters = self._flow_collector(switches)

        return {
            "timestamp": _utc_now(),
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "source_id": source_id,
            "destination_id": destination_id,
            "source_mn_name": src_info["mn_name"],
            "destination_mn_name": dst_info["mn_name"],
            "source_ip": src_info["ip"],
            "destination_ip": dst_ip,
            **metrics,
            "switch_flow_counters": counters,
            "message": (
                f"Live iperf3 {src_info['mn_name']} -> {dst_info['mn_name']}: "
                f"{metrics['throughput_mbps']} Mbps ({metrics['duration_seconds']}s)."
            ),
        }

    def set_link_status(self, source_id, target_id, status):
        """Bring a real Mininet link down or up using net.configLinkStatus()."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("'source' node id is required")
        if not isinstance(target_id, str) or not target_id.strip():
            raise ValueError("'target' node id is required")
        if source_id == target_id:
            raise ValueError("Link endpoints must be different nodes")
        if status not in {"up", "down"}:
            raise ValueError("Link status must be 'up' or 'down'")

        pair = frozenset((source_id, target_id))
        with self._lock:
            if self._state != "running" or self._net is None or self._active_spec is None:
                raise BridgeError("No live Mininet network is running.", status_code=409)

            spec = self._active_spec
            mn_a = spec["id_to_mn_name"].get(source_id)
            mn_b = spec["id_to_mn_name"].get(target_id)
            if not mn_a or not mn_b:
                raise BridgeError(
                    f"Link between '{source_id}' and '{target_id}' not found in live topology",
                    status_code=404,
                )

            link_exists = any(
                frozenset((l["original_source"], l["original_target"])) == pair
                for l in spec["links"]
            )
            if not link_exists:
                raise BridgeError(
                    f"Link between '{source_id}' and '{target_id}' not found in live topology",
                    status_code=404,
                )

            if status == "up" and (
                source_id in self._failed_switches or target_id in self._failed_switches
            ):
                raise BridgeError(
                    "Cannot restore link while one of its switches is down. "
                    "Restore the switch first.",
                    status_code=409,
                )

            net = self._net
            already_in_state = (
                (status == "down" and pair in self._failed_links)
                or (status == "up" and pair not in self._failed_links)
            )

        if not already_in_state:
            logger.info(
                "Setting live Mininet link %s (%s) <-> %s (%s) to %s",
                source_id,
                mn_a,
                target_id,
                mn_b,
                status,
            )
            try:
                net.configLinkStatus(mn_a, mn_b, status)
            except Exception as exc:
                logger.exception("Failed to set live link status")
                raise BridgeError(
                    f"Failed to set live link '{source_id}' <-> '{target_id}' {status}: {exc}",
                    status_code=500,
                ) from exc

        with self._lock:
            if status == "down":
                self._failed_links.add(pair)
            else:
                self._failed_links.discard(pair)

        return {
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "changed": not already_in_state,
            "link": {
                "source": source_id,
                "target": target_id,
                "status": status,
            },
            "message": (
                f"Live Mininet link '{source_id}' <-> '{target_id}' is now {status}"
                if not already_in_state
                else f"Live Mininet link '{source_id}' <-> '{target_id}' is already {status}"
            ),
        }

    def set_switch_status(self, switch_id, status):
        """Fail or restore a real OVS switch in Mininet (links + OpenFlow controller)."""
        if not isinstance(switch_id, str) or not switch_id.strip():
            raise ValueError("'switch_id' is required")
        if status not in {"up", "down"}:
            raise ValueError("Switch status must be 'up' or 'down'")

        with self._lock:
            if self._state != "running" or self._net is None or self._active_spec is None:
                raise BridgeError("No live Mininet network is running.", status_code=409)

            spec = self._active_spec
            sw_spec = next(
                (sw for sw in spec["switches"] if sw["id"] == switch_id),
                None,
            )
            if sw_spec is None:
                raise BridgeError(
                    f"Switch '{switch_id}' not found in live topology",
                    status_code=404,
                )

            already_in_state = (
                (status == "down" and switch_id in self._failed_switches)
                or (status == "up" and switch_id not in self._failed_switches)
            )
            net = self._net
            sw_mn = sw_spec["mn_name"]

            # Collect links attached to this switch
            attached_links = []
            for link in spec["links"]:
                if link["original_source"] == switch_id:
                    attached_links.append((link["original_target"], link["target"]))
                elif link["original_target"] == switch_id:
                    attached_links.append((link["original_source"], link["source"]))

            failed_links_snapshot = set(self._failed_links)
            failed_switches_snapshot = set(self._failed_switches)

        if not already_in_state:
            try:
                if status == "down":
                    logger.info(
                        "Failing live switch %s (%s): disconnecting controller & links",
                        switch_id,
                        sw_mn,
                    )
                    for _nbr_id, nbr_mn in attached_links:
                        net.configLinkStatus(sw_mn, nbr_mn, "down")
                    self._ovs_controller_toggler(
                        sw_mn, "disconnect", self.controller_ip, self.controller_port
                    )
                else:
                    logger.info(
                        "Restoring live switch %s (%s): reconnecting controller & links",
                        switch_id,
                        sw_mn,
                    )
                    self._ovs_controller_toggler(
                        sw_mn, "connect", self.controller_ip, self.controller_port
                    )
                    self._switch_waiter([sw_spec], timeout=8)
                    for nbr_id, nbr_mn in attached_links:
                        pair = frozenset((switch_id, nbr_id))
                        if (
                            pair not in failed_links_snapshot
                            and nbr_id not in failed_switches_snapshot
                        ):
                            net.configLinkStatus(sw_mn, nbr_mn, "up")
            except Exception as exc:
                logger.exception("Failed to %s live switch %s", status, switch_id)
                raise BridgeError(
                    f"Failed to set live switch '{switch_id}' {status}: {exc}",
                    status_code=500,
                ) from exc

        with self._lock:
            if status == "down":
                self._failed_switches.add(switch_id)
                if sw_mn in self._connected_switches:
                    self._connected_switches.remove(sw_mn)
            else:
                self._failed_switches.discard(switch_id)
                if sw_mn not in self._connected_switches:
                    self._connected_switches.append(sw_mn)
                    self._connected_switches.sort()

        return {
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "changed": not already_in_state,
            "switch": {
                **sw_spec,
                "status": status,
            },
            "message": (
                f"Live OVS switch '{switch_id}' ({sw_mn}) is now {status}"
                if not already_in_state
                else f"Live OVS switch '{switch_id}' ({sw_mn}) is already {status}"
            ),
        }


def create_bridge_server(manager, token, host=DEFAULT_BRIDGE_HOST, port=DEFAULT_BRIDGE_PORT):
    """Create a loopback-only authenticated ThreadingHTTPServer."""
    if host not in ALLOWED_BIND_HOSTS:
        raise ValueError(
            f"Refusing to bind Mininet bridge to non-loopback address '{host}'. "
            "Only 127.0.0.1 is allowed."
        )
    if not token or not token.strip():
        raise ValueError("Bridge authentication token must be non-empty.")

    expected_token = token.strip()

    class BridgeRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            logger.info("%s - %s", self.client_address[0], fmt % args)

        def _send_json(self, payload, status_code=200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _is_authorized(self):
            provided = self.headers.get(TOKEN_HEADER, "")
            return hmac.compare_digest(provided, expected_token)

        def _read_json_body(self):
            raw_len = self.headers.get("Content-Length", "0")
            try:
                content_length = int(raw_len)
            except ValueError:
                raise BridgeError("Invalid Content-Length header", status_code=400)

            if content_length < 0 or content_length > MAX_BODY_BYTES:
                raise BridgeError("Request payload size out of bounds", status_code=413)

            if content_length == 0:
                return {}

            raw = self.rfile.read(content_length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise BridgeError(f"Malformed JSON body: {exc}", status_code=400) from exc

            if not isinstance(data, dict):
                raise BridgeError("Request body must be a JSON object", status_code=400)
            return data

        def do_GET(self):  # noqa: N802
            if not self._is_authorized():
                self._send_json({"error": "Unauthorized"}, status_code=401)
                return

            if self.path == "/status":
                self._send_json(manager.get_status(), status_code=200)
                return

            if self.path == "/telemetry":
                self._send_json(manager.get_telemetry(), status_code=200)
                return

            self._send_json({"error": "Not found"}, status_code=404)

        def do_POST(self):  # noqa: N802
            if not self._is_authorized():
                self._send_json({"error": "Unauthorized"}, status_code=401)
                return

            try:
                if self.path == "/start":
                    payload = self._read_json_body()
                    status = manager.start(payload)
                    self._send_json(status, status_code=200)
                    return

                if self.path == "/stop":
                    status = manager.stop()
                    self._send_json(status, status_code=200)
                    return

                if self.path == "/verify":
                    result = manager.verify()
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/ping-pair":
                    payload = self._read_json_body()
                    result = manager.ping_pair(
                        source_id=payload.get("source_id"),
                        destination_id=payload.get("destination_id"),
                        count=payload.get("count", 4),
                    )
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/iperf-pair":
                    payload = self._read_json_body()
                    result = manager.measure_throughput(
                        source_id=payload.get("source_id"),
                        destination_id=payload.get("destination_id"),
                        duration=payload.get("duration", 3),
                    )
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/fail-link":
                    payload = self._read_json_body()
                    result = manager.set_link_status(
                        source_id=payload.get("source"),
                        target_id=payload.get("target"),
                        status="down",
                    )
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/restore-link":
                    payload = self._read_json_body()
                    result = manager.set_link_status(
                        source_id=payload.get("source"),
                        target_id=payload.get("target"),
                        status="up",
                    )
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/fail-switch":
                    payload = self._read_json_body()
                    result = manager.set_switch_status(
                        switch_id=payload.get("switch_id"),
                        status="down",
                    )
                    self._send_json(result, status_code=200)
                    return

                if self.path == "/restore-switch":
                    payload = self._read_json_body()
                    result = manager.set_switch_status(
                        switch_id=payload.get("switch_id"),
                        status="up",
                    )
                    self._send_json(result, status_code=200)
                    return

                self._send_json({"error": "Not found"}, status_code=404)
            except BridgeError as exc:
                self._send_json({"error": str(exc)}, status_code=exc.status_code)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status_code=400)

    server = ThreadingHTTPServer((host, port), BridgeRequestHandler)
    server.daemon_threads = True
    return server


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the authenticated loopback-only Mininet control bridge."
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_BRIDGE_PORT,
        help=f"Loopback TCP port (default: {DEFAULT_BRIDGE_PORT})",
    )
    parser.add_argument(
        "--controller-ip",
        default=DEFAULT_CONTROLLER_IP,
        help=f"OS-Ken controller IP (default: {DEFAULT_CONTROLLER_IP})",
    )
    parser.add_argument(
        "--controller-port",
        type=int,
        default=DEFAULT_CONTROLLER_PORT,
        help=f"OS-Ken controller port (default: {DEFAULT_CONTROLLER_PORT})",
    )
    parser.add_argument(
        "--token-file",
        default=None,
        help="Path to file containing the required shared bridge auth token.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    log_handlers = [logging.StreamHandler()]
    try:
        log_handlers.append(logging.FileHandler("/tmp/sdn_mininet_bridge.log"))
    except OSError:
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=log_handlers,
    )
    args = parse_args(argv)

    if hasattr(os, "geteuid") and os.geteuid() != 0:
        logger.error(
            "Mininet bridge requires root privileges. Run with: "
            "./integration/start_mininet_service.sh"
        )
        return 1

    lock_path = f"/tmp/sdn_mininet_bridge_{args.port}.lock"
    lock_file = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        logger.error(
            "Another Mininet bridge instance is already running on port %d. "
            "Stop it first (sudo pkill -f integration.mininet_service && ./integration/stop_mininet.sh).",
            args.port,
        )
        return 1
    lock_file.write(f"{os.getpid()}\n")
    lock_file.flush()

    try:
        token = load_bridge_token(token_file=args.token_file)
    except ValueError as exc:
        logger.error("Authentication configuration error: %s", exc)
        return 2

    manager = MininetBridgeManager(
        controller_ip=args.controller_ip,
        controller_port=args.controller_port,
    )
    server = create_bridge_server(
        manager=manager,
        token=token,
        host=DEFAULT_BRIDGE_HOST,
        port=args.port,
    )

    def _cleanup():
        try:
            manager.stop()
        except Exception as exc:
            logger.error("Cleanup error on shutdown: %s", exc)

    atexit.register(_cleanup)

    def _handle_signal(signum, _frame):
        logger.info("Received signal %s; shutting down Mininet bridge cleanly...", signum)
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info(
        "Mininet bridge listening on http://%s:%d (auth required, OS-Ken=%s:%d)",
        DEFAULT_BRIDGE_HOST,
        args.port,
        args.controller_ip,
        args.controller_port,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()
        _cleanup()
    return 0


if __name__ == "__main__":
    sys.exit(main())
