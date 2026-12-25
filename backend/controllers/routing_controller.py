from flask import Blueprint, request, jsonify
from backend.controllers.topology_controller import topology_manager
from backend.routing.routing_engine import RoutingEngine

routing_api = Blueprint("routing_api", __name__)


def _parse_route_request():
    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return None, None, (jsonify({"error": "Request body must be a JSON object"}), 400)

    source = data.get("source")
    destination = data.get("destination")

    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(destination, str)
        or not destination.strip()
    ):
        return None, None, (
            jsonify({"error": "Source and destination are required"}),
            400,
        )

    return source, destination, None


def _check_endpoint_down(source, destination):
    source_node = topology_manager.get_node(source)
    dest_node = topology_manager.get_node(destination)

    if source_node and source_node["status"] == "down":
        return {"error": f"Source node '{source}' is currently down"}

    if dest_node and dest_node["status"] == "down":
        return {"error": f"Destination node '{destination}' is currently down"}

    return None


@routing_api.route("/api/route", methods=["POST"])
def calculate_route():
    source, destination, error_response = _parse_route_request()
    if error_response:
        return error_response

    down_error = _check_endpoint_down(source, destination)
    if down_error:
        return jsonify(down_error), 404

    routing_engine = RoutingEngine(topology_manager.get_active_graph())
    endpoint_nodes = {
        node_id
        for node_id, node in topology_manager.nodes.items()
        if node["type"] in topology_manager.ENDPOINT_TYPES
    }

    result = routing_engine.find_shortest_path(
        source,
        destination,
        non_transit_nodes=endpoint_nodes,
    )

    if "error" in result:
        return jsonify(result), 404

    topology_manager.set_active_route(
        source=result["source"],
        destination=result["destination"],
        path=result["path"],
        total_cost=result["total_cost"],
        hops=result["hops"],
        status="active",
    )

    return jsonify(result)


@routing_api.route("/api/routes", methods=["POST"])
def calculate_multiple_routes():
    source, destination, error_response = _parse_route_request()
    if error_response:
        return error_response

    down_error = _check_endpoint_down(source, destination)
    if down_error:
        return jsonify(down_error), 404

    routing_engine = RoutingEngine(topology_manager.get_active_graph())
    endpoint_nodes = {
        node_id
        for node_id, node in topology_manager.nodes.items()
        if node["type"] in topology_manager.ENDPOINT_TYPES
    }

    result = routing_engine.find_multiple_paths(
        source,
        destination,
        non_transit_nodes=endpoint_nodes,
    )

    if isinstance(result, dict) and "error" in result:
        return jsonify(result), 404

    return jsonify({
        "source": source,
        "destination": destination,
        "routes": result,
    })