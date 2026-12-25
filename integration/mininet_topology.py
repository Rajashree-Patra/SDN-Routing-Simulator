#!/usr/bin/env python3
"""Minimal Mininet + Open vSwitch topology for Phase 4B verification.

Topology:
    h1 (10.0.0.1/24) --- s1 (OpenFlow 1.3) --- h2 (10.0.0.2/24)
                              |
                    Remote OS-Ken Controller
                         127.0.0.1:6653

Run with system Python and root privileges (NOT the project venv):
    sudo /usr/bin/python3 integration/mininet_topology.py --mode verify
    sudo /usr/bin/python3 integration/mininet_topology.py --mode cli
"""

import argparse
import logging
import os
import re
import signal
import subprocess
import sys
import time

DEFAULT_CONTROLLER_IP = "127.0.0.1"
DEFAULT_CONTROLLER_PORT = 6653
OPENFLOW_VERSION = "OpenFlow13"
SWITCH_NAME = "s1"
HOST_1_IP = "10.0.0.1/24"
HOST_2_IP = "10.0.0.2/24"
PING_COUNT = 4

logger = logging.getLogger("sdn_mininet_integration")


def build_topology_spec(
    controller_ip=DEFAULT_CONTROLLER_IP,
    controller_port=DEFAULT_CONTROLLER_PORT,
):
    """Return a pure-Python description of the minimal Phase 4B topology."""
    return {
        "controller": {
            "name": "c0",
            "ip": controller_ip,
            "port": controller_port,
        },
        "switch": {
            "name": SWITCH_NAME,
            "dpid": "0000000000000001",
            "protocols": OPENFLOW_VERSION,
        },
        "hosts": [
            {"name": "h1", "ip": HOST_1_IP},
            {"name": "h2", "ip": HOST_2_IP},
        ],
        "links": [
            ("h1", SWITCH_NAME),
            ("h2", SWITCH_NAME),
        ],
    }


def parse_ping_packet_loss(ping_output):
    """Extract packet loss percentage from standard Linux ping output."""
    match = re.search(r"(\d+(?:\.\d+)?)%\s+packet loss", ping_output)
    if not match:
        return None
    return float(match.group(1))


def _check_root():
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        logger.error(
            "Mininet requires root privileges. Run with: "
            "sudo /usr/bin/python3 integration/mininet_topology.py"
        )
        sys.exit(1)


def _run_cmd(cmd):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )


def _wait_for_controller_connection(timeout=10):
    """Poll OVS until s1 reports is_connected: true."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = _run_cmd(
            ["ovs-vsctl", "get-controller", SWITCH_NAME]
        )
        show_result = _run_cmd(
            ["ovs-vsctl", "show"]
        )
        if (
            result.returncode == 0
            and result.stdout.strip()
            and "is_connected: true" in show_result.stdout
        ):
            logger.info(
                "OVS switch %s connected to controller %s",
                SWITCH_NAME,
                result.stdout.strip(),
            )
            return True
        time.sleep(0.5)

    logger.warning(
        "Timed out after %ss waiting for %s to report is_connected: true. "
        "Make sure OS-Ken is running on %s:%s.",
        timeout,
        SWITCH_NAME,
        DEFAULT_CONTROLLER_IP,
        DEFAULT_CONTROLLER_PORT,
    )
    return False


def _log_openflow_status():
    protocols = _run_cmd(
        ["ovs-vsctl", "get", "bridge", SWITCH_NAME, "protocols"]
    )
    logger.info(
        "OVS bridge %s protocols: %s",
        SWITCH_NAME,
        protocols.stdout.strip() or protocols.stderr.strip(),
    )

    ofctl_show = _run_cmd(
        ["ovs-ofctl", "-O", OPENFLOW_VERSION, "show", SWITCH_NAME]
    )
    if ofctl_show.returncode == 0:
        first_line = ofctl_show.stdout.splitlines()[0] if ofctl_show.stdout else ""
        logger.info("OpenFlow 1.3 handshake check: %s", first_line)
    else:
        logger.warning(
            "ovs-ofctl show failed: %s",
            ofctl_show.stderr.strip(),
        )


def _log_flows():
    flows = _run_cmd(
        ["ovs-ofctl", "-O", OPENFLOW_VERSION, "dump-flows", SWITCH_NAME]
    )
    if flows.returncode == 0:
        logger.info("OpenFlow 1.3 flow table for %s:\n%s", SWITCH_NAME, flows.stdout.strip())
    else:
        logger.warning("Could not dump flows: %s", flows.stderr.strip())


def run_topology(controller_ip, controller_port, mode, ping_count=PING_COUNT):
    _check_root()

    # Import Mininet lazily so module import and unit tests work without root.
    from mininet.cli import CLI
    from mininet.link import TCLink
    from mininet.log import setLogLevel
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
    from mininet.topo import Topo

    setLogLevel("info")
    spec = build_topology_spec(controller_ip, controller_port)

    class MinimalSDNTopo(Topo):
        def build(self):
            sw = self.addSwitch(
                spec["switch"]["name"],
                dpid=spec["switch"]["dpid"],
                protocols=spec["switch"]["protocols"],
            )
            for host in spec["hosts"]:
                self.addHost(host["name"], ip=host["ip"])
            for src, dst in spec["links"]:
                self.addLink(src, dst)

    topo = MinimalSDNTopo()
    controller = RemoteController(
        spec["controller"]["name"],
        ip=spec["controller"]["ip"],
        port=spec["controller"]["port"],
    )

    logger.info(
        "Starting minimal Mininet topology (h1, h2, s1) with %s "
        "and remote controller %s:%s",
        OPENFLOW_VERSION,
        controller_ip,
        controller_port,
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
        net.start()
        connected = _wait_for_controller_connection(timeout=10)
        _log_openflow_status()

        if mode == "cli":
            logger.info("Opening Mininet CLI. Type 'exit' to stop cleanly.")
            CLI(net)
            return 0

        if not connected:
            logger.error("Controller connection was not established.")
            return 1

        h1 = net.get("h1")
        h2 = net.get("h2")
        logger.info(
            "Running ping test: h1 (%s) -> h2 (%s), count=%d",
            h1.IP(),
            h2.IP(),
            ping_count,
        )
        ping_output = h1.cmd(f"ping -c {ping_count} {h2.IP()}")
        logger.info("Ping output:\n%s", ping_output.strip())

        _log_flows()

        packet_loss = parse_ping_packet_loss(ping_output)
        if packet_loss is None or packet_loss > 0:
            logger.error(
                "Ping verification FAILED (packet_loss=%s%%).",
                packet_loss,
            )
            return 1

        logger.info("Ping verification PASSED (0%% packet loss).")
        return 0
    finally:
        logger.info("Stopping Mininet network and cleaning up...")
        net.stop()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the Phase 4B minimal Mininet + OS-Ken verification topology."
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
        help=f"Remote OS-Ken controller TCP port (default: {DEFAULT_CONTROLLER_PORT})",
    )
    parser.add_argument(
        "--mode",
        choices=("verify", "cli"),
        default="verify",
        help="'verify' runs ping check and exits; 'cli' opens interactive Mininet CLI.",
    )
    parser.add_argument(
        "--ping-count",
        type=int,
        default=PING_COUNT,
        help=f"Number of ICMP echo requests in verify mode (default: {PING_COUNT})",
    )
    return parser.parse_args(argv)


def main(argv=None):
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)
    if args.controller_port < 1 or args.controller_port > 65535:
        logger.error("Controller port must be between 1 and 65535.")
        return 2
    if args.ping_count < 1:
        logger.error("Ping count must be at least 1.")
        return 2
    return run_topology(
        controller_ip=args.controller_ip,
        controller_port=args.controller_port,
        mode=args.mode,
        ping_count=args.ping_count,
    )


if __name__ == "__main__":
    sys.exit(main())
