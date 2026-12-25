#!/usr/bin/env python3
"""Dynamic topology validator and Mininet specification builder (Phase 4C).

Converts a saved SDN Routing Simulator topology JSON object (either the
GET /api/topology format using 'links' or the POST /api/topology format using
'edges') into a validated Mininet network specification.

Router nodes are intentionally NOT silently converted into hosts or switches;
they are rejected with a clear error message until real router support is added.
"""

import json
import math
from pathlib import Path

MAX_NODES = 40
SUPPORTED_LIVE_NODE_TYPES = {"host", "server", "switch"}
KNOWN_NODE_TYPES = {"host", "server", "switch", "router", "firewall"}
OPENFLOW_VERSION = "OpenFlow13"
DEFAULT_CONTROLLER_IP = "127.0.0.1"
DEFAULT_CONTROLLER_PORT = 6653
IP_SUBNET_PREFIX = "10.0.0"
IP_PREFIX_LENGTH = 24


def load_topology_json(file_path):
    """Load and parse a topology JSON file from disk."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Topology file not found: {path}")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in topology file '{path}': {exc}") from exc

    return data


def _extract_links(topology_data):
    """Accept either 'links' (GET /api/topology) or 'edges' (POST /api/topology)."""
    if "links" in topology_data:
        raw_links = topology_data["links"]
        field_name = "links"
    elif "edges" in topology_data:
        raw_links = topology_data["edges"]
        field_name = "edges"
    else:
        raise ValueError("Topology JSON must contain a 'links' or 'edges' list")

    if not isinstance(raw_links, list):
        raise ValueError(f"'{field_name}' must be a list")

    return raw_links


def _validate_weight(weight, index):
    if isinstance(weight, bool) or not isinstance(weight, (int, float)):
        raise ValueError(
            f"Link at index {index} weight must be a positive finite number"
        )

    try:
        is_valid = math.isfinite(weight) and weight > 0
    except OverflowError:
        is_valid = False

    if not is_valid:
        raise ValueError(
            f"Link at index {index} weight must be a positive finite number"
        )

    return float(weight)


def _has_switch_cycle(switches, links):
    """Detect cycles in the switch-to-switch subgraph (relevant for flooding controllers)."""
    switch_ids = {sw["id"] for sw in switches}
    adjacency = {sw_id: [] for sw_id in switch_ids}

    for link in links:
        src = link["original_source"]
        dst = link["original_target"]
        if src in switch_ids and dst in switch_ids:
            adjacency[src].append(dst)
            adjacency[dst].append(src)

    visited = set()

    def _dfs(node_id, parent_id):
        visited.add(node_id)
        for neighbor in adjacency[node_id]:
            if neighbor not in visited:
                if _dfs(neighbor, node_id):
                    return True
            elif neighbor != parent_id:
                return True
        return False

    for sw_id in switch_ids:
        if sw_id not in visited and _dfs(sw_id, None):
            return True

    return False


def build_mininet_spec(
    topology_data,
    controller_ip=DEFAULT_CONTROLLER_IP,
    controller_port=DEFAULT_CONTROLLER_PORT,
):
    """Validate a saved topology dict and return a Mininet build specification.

    Returns a dictionary containing:
      - controller: { name, ip, port }
      - hosts: [{ id, mn_name, label, ip, status }]
      - switches: [{ id, mn_name, label, dpid, protocols, status }]
      - links: [{ source, target, original_source, original_target, weight, status }]
      - id_to_mn_name: { original_id: mininet_short_name }
      - mn_name_to_id: { mininet_short_name: original_id }
      - warnings: [str, ...]
    """
    if not isinstance(topology_data, dict):
        raise ValueError("Topology payload must be a JSON object")

    nodes = topology_data.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("'nodes' must be a list")

    if len(nodes) == 0:
        raise ValueError("Topology must contain at least one node")

    if len(nodes) > MAX_NODES:
        raise ValueError(
            f"Topology cannot contain more than {MAX_NODES} nodes "
            f"(received {len(nodes)})"
        )

    raw_links = _extract_links(topology_data)

    if not isinstance(controller_ip, str) or not controller_ip.strip():
        raise ValueError("Controller IP must be a non-empty string")

    if (
        isinstance(controller_port, bool)
        or not isinstance(controller_port, int)
        or not (1 <= controller_port <= 65535)
    ):
        raise ValueError("Controller port must be an integer between 1 and 65535")

    seen_ids = set()
    unsupported_ids = []
    hosts = []
    switches = []
    id_to_mn_name = {}
    mn_name_to_id = {}

    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise ValueError(f"Node at index {index} must be an object")

        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError(f"Node at index {index} requires a non-empty id")

        if node_id in seen_ids:
            raise ValueError(f"Duplicate node id: '{node_id}'")

        node_type = node.get("type")
        if not isinstance(node_type, str) or node_type not in KNOWN_NODE_TYPES:
            raise ValueError(
                f"Node '{node_id}' has invalid type '{node_type}'; "
                f"expected one of {', '.join(sorted(KNOWN_NODE_TYPES))}"
            )

        label = node.get("label", node_id)
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"Node '{node_id}' requires a non-empty label")

        status = node.get("status", "up")
        if not isinstance(status, str) or status not in {"up", "down"}:
            raise ValueError(
                f"Node '{node_id}' has invalid status '{status}'; "
                "expected 'up' or 'down'"
            )

        seen_ids.add(node_id)

        if node_type in {"router", "firewall"}:
            unsupported_ids.append(f"{node_id} ({node_type})")
            continue

        if node_type in {"host", "server"}:
            host_num = len(hosts) + 1
            mn_name = f"h{host_num}"
            ip = f"{IP_SUBNET_PREFIX}.{host_num}/{IP_PREFIX_LENGTH}"
            hosts.append({
                "id": node_id,
                "mn_name": mn_name,
                "node_type": node_type,
                "label": label,
                "ip": ip,
                "status": status,
            })
            id_to_mn_name[node_id] = mn_name
            mn_name_to_id[mn_name] = node_id
        elif node_type == "switch":
            sw_num = len(switches) + 1
            mn_name = f"s{sw_num}"
            dpid = f"{sw_num:016x}"
            switches.append({
                "id": node_id,
                "mn_name": mn_name,
                "label": label,
                "dpid": dpid,
                "protocols": OPENFLOW_VERSION,
                "status": status,
            })
            id_to_mn_name[node_id] = mn_name
            mn_name_to_id[mn_name] = node_id

    if unsupported_ids:
        joined = ", ".join(unsupported_ids)
        raise ValueError(
            f"Router and firewall nodes are not yet supported in live Mininet mode: {joined}. "
            "Use graph simulation mode for routers/firewalls, or remove them to deploy to live Mininet."
        )

    links = []
    seen_pairs = set()

    for index, link in enumerate(raw_links):
        if not isinstance(link, dict):
            raise ValueError(f"Link at index {index} must be an object")

        source = link.get("source")
        target = link.get("target")
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or source not in seen_ids
            or target not in seen_ids
        ):
            raise ValueError(
                f"Link at index {index} must reference existing node ids"
            )

        if source == target:
            raise ValueError(
                f"Link at index {index} cannot connect node '{source}' to itself"
            )

        pair = frozenset((source, target))
        if pair in seen_pairs:
            raise ValueError(
                f"Duplicate link between '{source}' and '{target}'"
            )

        weight = _validate_weight(link.get("weight", 1), index)
        status = link.get("status", "up")
        if not isinstance(status, str) or status not in {"up", "down"}:
            raise ValueError(
                f"Link at index {index} has invalid status '{status}'; "
                "expected 'up' or 'down'"
            )

        seen_pairs.add(pair)
        links.append({
            "source": id_to_mn_name[source],
            "target": id_to_mn_name[target],
            "original_source": source,
            "original_target": target,
            "weight": weight,
            "status": status,
        })

    warnings = []
    if _has_switch_cycle(switches, links):
        warnings.append(
            "Topology contains a switch cycle. The Phase 4A MAC-learning "
            "controller does not implement STP or shortest-path loop prevention, "
            "so broadcast storms may occur during ARP/flooding."
        )

    return {
        "controller": {
            "name": "c0",
            "ip": controller_ip,
            "port": controller_port,
        },
        "hosts": hosts,
        "switches": switches,
        "links": links,
        "id_to_mn_name": id_to_mn_name,
        "mn_name_to_id": mn_name_to_id,
        "warnings": warnings,
    }


def format_spec_summary(spec):
    """Format a human-readable summary of a validated Mininet spec."""
    lines = [
        f"Controller: {spec['controller']['ip']}:{spec['controller']['port']} "
        f"(OpenFlow 1.3)",
        f"Hosts ({len(spec['hosts'])}):",
    ]
    for host in spec["hosts"]:
        lines.append(
            f"  - {host['mn_name']} <- {host['id']} ({host['label']}) [{host['ip']}]"
        )
    lines.append(f"Switches ({len(spec['switches'])}):")
    for sw in spec["switches"]:
        lines.append(
            f"  - {sw['mn_name']} <- {sw['id']} ({sw['label']}) "
            f"[dpid={sw['dpid']}, protocols={sw['protocols']}]"
        )
    lines.append(f"Links ({len(spec['links'])}):")
    for link in spec["links"]:
        lines.append(
            f"  - {link['source']} <-> {link['target']} "
            f"({link['original_source']} <-> {link['original_target']}, "
            f"weight={link['weight']})"
        )
    for warning in spec["warnings"]:
        lines.append(f"WARNING: {warning}")
    return "\n".join(lines)
