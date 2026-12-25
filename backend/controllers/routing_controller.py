from flask import Blueprint, request, jsonify
from backend.controllers.topology_controller import topology_manager
from backend.routing.routing_engine import RoutingEngine

routing_api = Blueprint("routing_api", __name__)


@routing_api.route("/api/route", methods=["POST"])
def calculate_route():
    data = request.get_json()

    source = data.get("source")
    destination = data.get("destination")

    if not source or not destination:
        return jsonify({"error": "Source and destination are required"}), 400

    routing_engine = RoutingEngine(topology_manager.graph)

    result = routing_engine.find_shortest_path(
        source,
        destination
    )

    if "error" in result:
        return jsonify(result), 404

    return jsonify(result)
@routing_api.route("/api/routes", methods=["POST"])
def calculate_multiple_routes():

    data = request.get_json()

    source = data.get("source")
    destination = data.get("destination")

    if not source or not destination:
        return jsonify({
            "error": "Source and destination are required"
        }), 400

    routing_engine = RoutingEngine(topology_manager.graph)

    result = routing_engine.find_multiple_paths(
        source,
        destination
    )

    if isinstance(result, dict) and "error" in result:
        return jsonify(result), 404

    return jsonify({
        "source": source,
        "destination": destination,
        "routes": result
    })