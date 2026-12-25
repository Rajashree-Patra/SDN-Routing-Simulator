from flask import Blueprint, request, jsonify
from backend.topology.topology_manager import TopologyManager

topology_api = Blueprint("topology_api", __name__)

topology_manager = TopologyManager()


@topology_api.route("/api/topology", methods=["GET"])
def get_topology():
    return jsonify(topology_manager.get_topology())


@topology_api.route("/api/topology", methods=["POST"])
def save_topology():
    data = request.get_json()

    topology_manager.clear()

    for node in data.get("nodes", []):
        topology_manager.add_node(
            node["id"],
            node.get("type", "host"),
            node.get("label", node["id"])
        )

    for link in data.get("edges", []):
        topology_manager.add_link(
    link["source"],
    link["target"],
    link.get("weight", 1)
)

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