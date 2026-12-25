from flask import Blueprint, jsonify, request

from backend.controllers.topology_controller import topology_manager
from backend.routing.routing_engine import RoutingEngine

simulation_api = Blueprint("simulation_api", __name__)


def _parse_link_payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, None, (
            jsonify({"error": "Request body must be a JSON object"}),
            400,
        )

    source = data.get("source")
    target = data.get("target")

    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(target, str)
        or not target.strip()
    ):
        return None, None, (
            jsonify({"error": "Valid 'source' and 'target' node ids are required"}),
            400,
        )

    if source == target:
        return None, None, (
            jsonify({"error": "Link endpoints must be different nodes"}),
            400,
        )

    return source, target, None


def _parse_switch_payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (
            jsonify({"error": "Request body must be a JSON object"}),
            400,
        )

    switch_id = data.get("switch_id")
    if not isinstance(switch_id, str) or not switch_id.strip():
        return None, (
            jsonify({"error": "A valid 'switch_id' is required"}),
            400,
        )

    return switch_id, None


def _recalculate_active_route(reason, trigger_details):
    active = topology_manager.active_route
    if not active:
        return {
            "rerouted": False,
            "route_lost": False,
            "active_route": None,
        }

    previous_path = list(active["path"]) if active.get("path") else None
    previous_cost = active.get("total_cost")
    source = active["source"]
    destination = active["destination"]

    engine = RoutingEngine(topology_manager.get_active_graph())
    result = engine.find_shortest_path(source, destination)

    if "error" in result:
        topology_manager.set_active_route(
            source=source,
            destination=destination,
            path=None,
            total_cost=None,
            hops=None,
            status="unreachable",
        )
        topology_manager.record_event(
            "route_lost",
            f"No alternative route available between '{source}' and '{destination}' after {reason}.",
            source=source,
            destination=destination,
            previous_path=previous_path,
            previous_cost=previous_cost,
            new_path=None,
            new_cost=None,
            reason=reason,
            **trigger_details,
        )
        return {
            "rerouted": False,
            "route_lost": True,
            "active_route": topology_manager.active_route,
            "error": result["error"],
        }

    topology_manager.set_active_route(
        source=result["source"],
        destination=result["destination"],
        path=result["path"],
        total_cost=result["total_cost"],
        hops=result["hops"],
        status="active",
    )

    if previous_path != result["path"]:
        topology_manager.increment_reroute_count()
        topology_manager.record_event(
            "route_rerouted",
            f"Route between '{source}' and '{destination}' rerouted after {reason}.",
            source=source,
            destination=destination,
            previous_path=previous_path,
            previous_cost=previous_cost,
            new_path=result["path"],
            new_cost=result["total_cost"],
            hops=result["hops"],
            reason=reason,
            **trigger_details,
        )
        return {
            "rerouted": True,
            "route_lost": False,
            "active_route": topology_manager.active_route,
        }

    return {
        "rerouted": False,
        "route_lost": False,
        "active_route": topology_manager.active_route,
    }


@simulation_api.route("/api/simulation/fail-link", methods=["POST"])
def fail_link():
    source, target, error_response = _parse_link_payload()
    if error_response:
        return error_response

    link = topology_manager.get_link(source, target)
    if link is None:
        return jsonify({
            "error": f"Link between '{source}' and '{target}' not found"
        }), 404

    changed, updated_link = topology_manager.set_link_status(source, target, "down")
    affected_route = topology_manager.is_link_on_active_route(source, target)

    if changed:
        topology_manager.record_event(
            "link_failed",
            f"Link between '{source}' and '{target}' failed.",
            link_source=source,
            link_target=target,
        )

    reroute_info = {
        "rerouted": False,
        "route_lost": False,
        "active_route": topology_manager.active_route,
    }
    if changed and affected_route:
        reroute_info = _recalculate_active_route(
            reason=f"link failure ({source} <-> {target})",
            trigger_details={"link_source": source, "link_target": target},
        )

    return jsonify({
        "message": (
            f"Link between '{source}' and '{target}' is now down"
            if changed
            else f"Link between '{source}' and '{target}' is already down"
        ),
        "link": updated_link,
        "rerouted": reroute_info["rerouted"],
        "route_lost": reroute_info["route_lost"],
        "active_route": reroute_info["active_route"],
        "reroute_count": topology_manager.reroute_count,
        "is_simulated": True,
    })


@simulation_api.route("/api/simulation/restore-link", methods=["POST"])
def restore_link():
    source, target, error_response = _parse_link_payload()
    if error_response:
        return error_response

    link = topology_manager.get_link(source, target)
    if link is None:
        return jsonify({
            "error": f"Link between '{source}' and '{target}' not found"
        }), 404

    changed, updated_link = topology_manager.set_link_status(source, target, "up")

    if changed:
        topology_manager.record_event(
            "link_restored",
            f"Link between '{source}' and '{target}' restored.",
            link_source=source,
            link_target=target,
        )

    return jsonify({
        "message": (
            f"Link between '{source}' and '{target}' is now up"
            if changed
            else f"Link between '{source}' and '{target}' is already up"
        ),
        "link": updated_link,
        "is_simulated": True,
    })


@simulation_api.route("/api/simulation/fail-switch", methods=["POST"])
def fail_switch():
    switch_id, error_response = _parse_switch_payload()
    if error_response:
        return error_response

    node = topology_manager.get_node(switch_id)
    if node is None:
        return jsonify({"error": f"Switch '{switch_id}' not found"}), 404

    if node["type"] != "switch":
        return jsonify({
            "error": f"Node '{switch_id}' is a '{node['type']}', not a switch"
        }), 400

    changed, updated_node = topology_manager.set_switch_status(switch_id, "down")
    affected_route = topology_manager.is_node_on_active_route(switch_id)

    if changed:
        topology_manager.record_event(
            "switch_failed",
            f"Switch '{switch_id}' failed.",
            switch_id=switch_id,
        )

    reroute_info = {
        "rerouted": False,
        "route_lost": False,
        "active_route": topology_manager.active_route,
    }
    if changed and affected_route:
        reroute_info = _recalculate_active_route(
            reason=f"switch failure ({switch_id})",
            trigger_details={"switch_id": switch_id},
        )

    return jsonify({
        "message": (
            f"Switch '{switch_id}' is now down"
            if changed
            else f"Switch '{switch_id}' is already down"
        ),
        "switch": updated_node,
        "rerouted": reroute_info["rerouted"],
        "route_lost": reroute_info["route_lost"],
        "active_route": reroute_info["active_route"],
        "reroute_count": topology_manager.reroute_count,
        "is_simulated": True,
    })


@simulation_api.route("/api/simulation/restore-switch", methods=["POST"])
def restore_switch():
    switch_id, error_response = _parse_switch_payload()
    if error_response:
        return error_response

    node = topology_manager.get_node(switch_id)
    if node is None:
        return jsonify({"error": f"Switch '{switch_id}' not found"}), 404

    if node["type"] != "switch":
        return jsonify({
            "error": f"Node '{switch_id}' is a '{node['type']}', not a switch"
        }), 400

    changed, updated_node = topology_manager.set_switch_status(switch_id, "up")

    if changed:
        topology_manager.record_event(
            "switch_restored",
            f"Switch '{switch_id}' restored.",
            switch_id=switch_id,
        )

    return jsonify({
        "message": (
            f"Switch '{switch_id}' is now up"
            if changed
            else f"Switch '{switch_id}' is already up"
        ),
        "switch": updated_node,
        "is_simulated": True,
    })


@simulation_api.route("/api/metrics", methods=["GET"])
def get_metrics():
    return jsonify(topology_manager.get_metrics())
