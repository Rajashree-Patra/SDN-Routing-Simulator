#!/usr/bin/env python3
"""CLI runner to launch a dynamic Mininet network from a saved topology JSON.

Supports:
  --mode dry-run : Validate topology and print Mininet mapping (no root needed)
  --mode verify  : Start Mininet, verify OVS/OpenFlow 1.3/flows/pingAll, stop cleanly
  --mode cli     : Start Mininet, print inspection summary, open interactive CLI

Examples:
  /usr/bin/python3 integration/dynamic_mininet_runner.py \
      --topology integration/sample_topologies/three_hosts_two_switches.json \
      --mode dry-run

  sudo /usr/bin/python3 integration/dynamic_mininet_runner.py \
      --topology integration/sample_topologies/three_hosts_two_switches.json \
      --mode verify

  sudo /usr/bin/python3 integration/dynamic_mininet_runner.py \
      --api-url http://127.0.0.1:5000/api/topology \
      --mode cli
"""

import argparse
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

# Ensure project root is on sys.path when invoked directly as a script
# (e.g., `sudo /usr/bin/python3 integration/dynamic_mininet_runner.py`).
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from integration.dynamic_topology_builder import (
    DEFAULT_CONTROLLER_IP,
    DEFAULT_CONTROLLER_PORT,
    OPENFLOW_VERSION,
    build_mininet_spec,
    format_spec_summary,
    load_topology_json,
)

logger = logging.getLogger("sdn_dynamic_mininet")


def _fetch_topology_from_api(api_url):
    try:
        with urllib.request.urlopen(api_url, timeout=5) as response:
            raw = response.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(
            f"Could not fetch topology from API '{api_url}': {exc}"
        ) from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON returned from API '{api_url}': {exc}"
        ) from exc


def _check_root():
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        logger.error(
            "Live Mininet mode requires root privileges. Run with sudo "
            "or use --mode dry-run to inspect the conversion without root."
        )
        sys.exit(1)


def _run_cmd(cmd):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )


def _wait_for_switches(switches, timeout=15):
    """Wait until all OVS switches report is_connected: true."""
    if not switches:
        return True

    pending = {sw["mn_name"] for sw in switches}
    deadline = time.time() + timeout

    while time.time() < deadline and pending:
        show_result = _run_cmd(["ovs-vsctl", "show"])
        show_text = show_result.stdout

        for sw_name in list(pending):
            ctrl_result = _run_cmd(["ovs-vsctl", "get-controller", sw_name])
            if (
                ctrl_result.returncode == 0
                and ctrl_result.stdout.strip()
                and f'Bridge "{sw_name}"' in show_text or f"Bridge {sw_name}" in show_text
            ):
                # Verify per-switch connection state accurately via block parsing.
                block_connected = _is_switch_connected(show_text, sw_name)
                if block_connected:
                    logger.info(
                        "Switch %s connected to controller %s",
                        sw_name,
                        ctrl_result.stdout.strip(),
                    )
                    pending.discard(sw_name)

        if pending:
            time.sleep(0.5)

    if pending:
        logger.warning(
            "Timed out waiting for switch(es) to connect: %s",
            ", ".join(sorted(pending)),
        )
        return False

    return True


def _is_switch_connected(ovs_show_output, switch_name):
    """Check whether ovs-vsctl show reports is_connected: true for switch_name."""
    in_bridge = False
    for line in ovs_show_output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Bridge "):
            target = stripped.split("Bridge ", 1)[1].strip().strip('"')
            in_bridge = target == switch_name
        elif in_bridge and "is_connected: true" in stripped:
            return True
    return False


def _inspect_live_network(net, spec):
    """Log active hosts, switches, links, controller connections, and flow tables."""
    logger.info("=== Active Mininet Hosts (%d) ===", len(net.hosts))
    for host in net.hosts:
        orig_id = spec["mn_name_to_id"].get(host.name, host.name)
        logger.info("  %s (id=%s) IP=%s MAC=%s", host.name, orig_id, host.IP(), host.MAC())

    logger.info("=== Active OVS Switches (%d) ===", len(net.switches))
    for sw in net.switches:
        orig_id = spec["mn_name_to_id"].get(sw.name, sw.name)
        proto = _run_cmd(["ovs-vsctl", "get", "bridge", sw.name, "protocols"])
        ctrl = _run_cmd(["ovs-vsctl", "get-controller", sw.name])
        logger.info(
            "  %s (id=%s) dpid=%s protocols=%s controller=%s",
            sw.name,
            orig_id,
            sw.dpid,
            proto.stdout.strip() or proto.stderr.strip(),
            ctrl.stdout.strip() or ctrl.stderr.strip(),
        )

    logger.info("=== Active Links (%d) ===", len(net.links))
    for link in net.links:
        logger.info("  %s <-> %s", link.intf1.name, link.intf2.name)


def _dump_flow_tables(switches):
    logger.info("=== OpenFlow 1.3 Flow Tables ===")
    for sw in switches:
        sw_name = sw["mn_name"]
        result = _run_cmd(["ovs-ofctl", "-O", OPENFLOW_VERSION, "dump-flows", sw_name])
        if result.returncode == 0:
            logger.info("Flows for %s:\n%s", sw_name, result.stdout.strip())
        else:
            logger.warning("Failed to dump flows for %s: %s", sw_name, result.stderr.strip())


def run_live_mininet(spec, mode):
    _check_root()

    from mininet.cli import CLI
    from mininet.link import TCLink
    from mininet.log import setLogLevel
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
    from mininet.topo import Topo

    setLogLevel("info")

    class DynamicSDNTopo(Topo):
        def build(self):
            for sw in spec["switches"]:
                self.addSwitch(
                    sw["mn_name"],
                    dpid=sw["dpid"],
                    protocols=sw["protocols"],
                )
            for host in spec["hosts"]:
                self.addHost(
                    host["mn_name"],
                    ip=host["ip"],
                )
            for link in spec["links"]:
                self.addLink(link["source"], link["target"])

    topo = DynamicSDNTopo()
    controller = RemoteController(
        spec["controller"]["name"],
        ip=spec["controller"]["ip"],
        port=spec["controller"]["port"],
    )

    net = Mininet(
        topo=topo,
        switch=OVSSwitch,
        controller=controller,
        link=TCLink,
        autoSetMacs=True,
    )

    def _handle_signal(signum, _frame):
        logger.info("Received signal %s; stopping Mininet cleanly...", signum)
        net.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        logger.info("Starting dynamic Mininet network...")
        net.start()

        all_connected = _wait_for_switches(spec["switches"], timeout=15)
        _inspect_live_network(net, spec)

        if mode == "cli":
            logger.info(
                "Opening Mininet CLI. Useful commands: nodes, net, links, "
                "pingall, sh ovs-vsctl show, sh ovs-ofctl -O OpenFlow13 dump-flows s1"
            )
            CLI(net)
            return 0

        if not all_connected:
            logger.error("Not all switches connected to the OS-Ken controller.")
            return 1

        if len(net.hosts) < 2:
            logger.info("Fewer than 2 hosts present; skipping pingAll test.")
            _dump_flow_tables(spec["switches"])
            return 0

        logger.info("Running net.pingAll() across all hosts...")
        packet_loss = net.pingAll(timeout="2")
        logger.info("pingAll packet loss: %.1f%%", packet_loss)

        _dump_flow_tables(spec["switches"])

        if packet_loss > 0:
            logger.error("Dynamic topology pingAll FAILED (%.1f%% loss).", packet_loss)
            return 1

        logger.info("Dynamic topology pingAll PASSED (0.0% packet loss).")
        return 0
    finally:
        logger.info("Stopping dynamic Mininet network and cleaning up...")
        net.stop()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Build and run a dynamic Mininet network from a saved topology JSON."
    )
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument(
        "--topology",
        help="Path to a topology JSON file (supports 'links' or 'edges').",
    )
    source_group.add_argument(
        "--api-url",
        help="Fetch topology JSON from Flask (e.g. http://127.0.0.1:5000/api/topology).",
    )
    parser.add_argument(
        "--controller-ip",
        default=DEFAULT_CONTROLLER_IP,
        help=f"Remote OS-Ken controller IP (default: {DEFAULT_CONTROLLER_IP})",
    )
    parser.add_argument(
        "--controller-port",
        type=int,
        default=DEFAULT_CONTROLLER_PORT,
        help=f"Remote OS-Ken controller port (default: {DEFAULT_CONTROLLER_PORT})",
    )
    parser.add_argument(
        "--mode",
        choices=("dry-run", "verify", "cli"),
        default="verify",
        help="'dry-run' validates without root; 'verify' runs pingAll; 'cli' opens Mininet CLI.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)

    try:
        topology_data = (
            load_topology_json(args.topology)
            if args.topology
            else _fetch_topology_from_api(args.api_url)
        )
        spec = build_mininet_spec(
            topology_data,
            controller_ip=args.controller_ip,
            controller_port=args.controller_port,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("Topology error: %s", exc)
        return 1

    print(format_spec_summary(spec))

    if args.mode == "dry-run":
        logger.info("Dry-run validation succeeded (Mininet was NOT started).")
        return 0

    return run_live_mininet(spec, mode=args.mode)


if __name__ == "__main__":
    sys.exit(main())
