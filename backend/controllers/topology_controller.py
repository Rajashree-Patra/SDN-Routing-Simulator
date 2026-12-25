import math

from flask import Blueprint, request, jsonify
from backend.topology.topology_manager import TopologyManager

topology_api = Blueprint("topology_api", __name__)

topology_manager = TopologyManager()

NODE_TYPES = TopologyManager.NODE_TYPES


def _validate_topology(data):
    if not isinstance(data, dict):
        raise ValueError("Request body must be a JSON object")

    nodes = data.get("nodes")
    edges = data.get("edges")

    if not isinstance(nodes, list):
        raise ValueError("'nodes' must be a list")

    if not isinstance(edges, list):
        raise ValueError("'edges' must be a list")

    if len(nodes) > TopologyManager.MAX_NODES:
        raise ValueError(
            f"Topology cannot contain more than "
            f"{TopologyManager.MAX_NODES} nodes"
        )

    validated_nodes = []
    node_ids = set()

    for index, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise ValueError(f"Node at index {index} must be an object")

        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError(f"Node at index {index} requires a non-empty id")

        if node_id in node_ids:
            raise ValueError(f"Duplicate node id: {node_id}")

        node_type = node.get("type", "host")
        if not isinstance(node_type, str) or node_type not in NODE_TYPES:
            raise ValueError(
                f"Node '{node_id}' has an invalid type; expected one of "
                f"{', '.join(sorted(NODE_TYPES))}"
            )

        label = node.get("label", node_id)
        if not isinstance(label, str) or not label.strip():
            raise ValueError(f"Node '{node_id}' requires a non-empty label")

        node_ids.add(node_id)
        validated_nodes.append({
            "id": node_id,
            "type": node_type,
            "label": label,
        })

    validated_edges = []
    edge_pairs = set()

    for index, edge in enumerate(edges):
        if not isinstance(edge, dict):
            raise ValueError(f"Link at index {index} must be an object")

        source = edge.get("source")
        target = edge.get("target")
        if (
            not isinstance(source, str)
            or not isinstance(target, str)
            or source not in node_ids
            or target not in node_ids
        ):
            raise ValueError(
                f"Link at index {index} must reference existing node ids"
            )

        if source == target:
            raise ValueError(f"Link at index {index} cannot connect a node to itself")

        pair = frozenset((source, target))
        if pair in edge_pairs:
            raise ValueError(
                f"Duplicate link between '{source}' and '{target}'"
            )

        weight = edge.get("weight", 1)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise ValueError(
                f"Link at index {index} weight must be a positive finite number"
            )

        try:
            is_valid_weight = math.isfinite(weight) and weight > 0
        except OverflowError:
            is_valid_weight = False

        if not is_valid_weight:
            raise ValueError(
                f"Link at index {index} weight must be a positive finite number"
            )

        edge_pairs.add(pair)
        validated_edges.append({
            "source": source,
            "target": target,
            "weight": weight,
        })

    return validated_nodes, validated_edges


@topology_api.route("/api/topology", methods=["GET"])
def get_topology():
    return jsonify(topology_manager.get_topology())


@topology_api.route("/api/topology", methods=["POST"])
def save_topology():
    data = request.get_json(silent=True)

    try:
        nodes, edges = _validate_topology(data)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    if not topology_manager.replace_topology(nodes, edges):
        return jsonify({"error": "Topology could not be saved"}), 400

    return jsonify({
        "message": "Topology saved successfully",
        "topology": topology_manager.get_topology()
    })


@topology_api.route("/api/topology", methods=["DELETE"])
def clear_topology():
    topology_manager.clear()

    return jsonify({
        "message": "Topology cleared successfully"
    })