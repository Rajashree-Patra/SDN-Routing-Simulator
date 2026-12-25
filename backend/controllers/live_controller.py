"""Flask proxy & orchestration endpoints for live Mininet + OS-Ken (Phases 4D + 5C).

Flask remains completely unprivileged: it NEVER runs sudo, subprocesses,
or shell commands. All live Mininet operations are forwarded over loopback HTTP
to integration/mininet_service.py (127.0.0.1:5051) and OpenFlow 1.3 route
installations are forwarded over loopback HTTP to controller/sdn_controller.py
(127.0.0.1:8080).
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import urllib.error
from urllib.parse import urlparse
import urllib.request
import uuid

from flask import Blueprint, jsonify, request

from backend.controllers.topology_controller import topology_manager
from backend.routing.routing_engine import RoutingEngine

live_api = Blueprint("live_api", __name__)

DEFAULT_BRIDGE_URL = "http://127.0.0.1:5051"
DEFAULT_BRIDGE_TOKEN_FILE = Path.home() / ".sdn_mininet_bridge_token"
BRIDGE_TOKEN_HEADER = "X-Bridge-Token"

DEFAULT_CONTROLLER_URL = "http://127.0.0.1:8080"
DEFAULT_CONTROLLER_TOKEN_FILE = Path.home() / ".sdn_osken_controller_token"
CONTROLLER_TOKEN_HEADER = "X-Controller-Token"

ALLOWED_LOOPBACK_HOSTS = {"127.0.0.1", "localhost"}

_live_state = {
    "active_route": None,
    "previous_route": None,
    "reroute_count": 0,
    "event_history": [],
}

MAX_ANALYTICS_SAMPLES = 60

_analytics_session = {
    "session_id": str(uuid.uuid4())[:8],
    "started_at": datetime.now(timezone.utc).isoformat(),
    "latency_samples": [],
    "throughput_samples": [],
    "counter_samples": [],
    "reroute_durations_ms": [],
    "comparisons": [],
}


def reset_analytics_session():
    _analytics_session["session_id"] = str(uuid.uuid4())[:8]
    _analytics_session["started_at"] = datetime.now(timezone.utc).isoformat()
    _analytics_session["latency_samples"] = []
    _analytics_session["throughput_samples"] = []
    _analytics_session["counter_samples"] = []
    _analytics_session["reroute_durations_ms"] = []
    _analytics_session["comparisons"] = []


def _append_bounded(lst, item, max_len=MAX_ANALYTICS_SAMPLES):
    lst.append(item)
    if len(lst) > max_len:
        del lst[:-max_len]


def _current_route_label():
    active = _live_state["active_route"]
    if not active or not active.get("path"):
        return "unassigned"
    return " -> ".join(active["path"])


def _current_phase_tag():
    if _live_state["reroute_count"] == 0:
        return "initial"
    active = _live_state["active_route"]
    if active and active.get("status") == "unreachable":
        return "failed"
    return f"post_reroute_{_live_state['reroute_count']}"


def reset_live_state():
    _live_state["active_route"] = None
    _live_state["previous_route"] = None
    _live_state["reroute_count"] = 0
    _live_state["event_history"] = []
    reset_analytics_session()


topology_manager.register_reset_callback(reset_live_state)


def _record_live_event(event_type, message, **details):
    event = {
        "id": len(_live_state["event_history"]) + 1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": event_type,
        "message": message,
        "is_simulated": False,
        "metrics_source": "mininet_live",
        **details,
    }
    _live_state["event_history"].append(event)
    return event


def _is_link_on_path(path, source, target):
    if not path or len(path) < 2:
        return False
    target_pair = frozenset((source, target))
    return any(
        frozenset((path[i], path[i + 1])) == target_pair
        for i in range(len(path) - 1)
    )


def _perform_live_reroute(reason, trigger_details):
    active = _live_state["active_route"]
    if not active or not active.get("path"):
        return {
            "rerouted": False,
            "route_lost": False,
            "active_route": active,
            "previous_path": None,
        }

    previous_path = list(active["path"])
    previous_cost = active.get("total_cost")
    source = active["source"]
    destination = active["destination"]
    route_key = active.get("route_key")

    reroute_start = time.monotonic()
    engine = RoutingEngine(topology_manager.get_active_graph())
    endpoint_nodes = {
        node_id
        for node_id, node in topology_manager.nodes.items()
        if node["type"] in topology_manager.ENDPOINT_TYPES
    }
    result = engine.find_shortest_path(
        source,
        destination,
        non_transit_nodes=endpoint_nodes,
    )

    if "error" in result:
        if route_key:
            try:
                _call_controller(
                    "/routes/clear",
                    method="POST",
                    payload={"route_key": route_key},
                    timeout=5,
                )
            except ValueError:
                pass

        _live_state["previous_route"] = dict(active)
        _live_state["active_route"] = {
            "source": source,
            "destination": destination,
            "path": None,
            "total_cost": None,
            "hops": None,
            "route_key": route_key,
            "status": "unreachable",
        }
        topology_manager.set_active_route(
            source=source,
            destination=destination,
            path=None,
            total_cost=None,
            hops=None,
            status="unreachable",
        )
        _record_live_event(
            "live_route_lost",
            f"Live route between '{source}' and '{destination}' lost after {reason}; no alternative path exists.",
            source=source,
            destination=destination,
            previous_path=previous_path,
            previous_cost=previous_cost,
            new_path=None,
            reason=reason,
            **trigger_details,
        )
        return {
            "rerouted": False,
            "route_lost": True,
            "previous_path": previous_path,
            "active_route": _live_state["active_route"],
            "error": result["error"],
        }

    new_path = result["path"]
    bridge_code, bridge_status = _call_bridge("/status", method="GET", timeout=5)
    if bridge_code != 200 or not bridge_status.get("running"):
        raise RuntimeError(
            bridge_status.get("error", "Live Mininet bridge is not running")
        )

    translated = translate_path_to_hops(new_path, topology_manager, bridge_status)
    ctrl_payload = {
        "route_key": route_key or f"{translated['src_ip']}->{translated['dst_ip']}",
        "src_ip": translated["src_ip"],
        "dst_ip": translated["dst_ip"],
        "src_mac": translated["src_mac"],
        "dst_mac": translated["dst_mac"],
        "hops": [
            {
                "dpid": hop["dpid"],
                "forward_port": hop["forward_port"],
                "reverse_port": hop["reverse_port"],
            }
            for hop in translated["hops"]
        ],
    }

    ctrl_code, ctrl_body = _call_controller(
        "/routes/install",
        method="POST",
        payload=ctrl_payload,
        timeout=15,
    )
    if ctrl_code != 200:
        raise RuntimeError(
            ctrl_body.get("error", "OS-Ken failed to install replacement route")
        )

    reroute_time_ms = round((time.monotonic() - reroute_start) * 1000.0, 2)
    _append_bounded(
        _analytics_session["reroute_durations_ms"],
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "duration_ms": reroute_time_ms,
            "reason": reason,
            "previous_path": previous_path,
            "new_path": new_path,
        },
    )

    _live_state["previous_route"] = dict(active)
    _live_state["reroute_count"] += 1
    _live_state["active_route"] = {
        "source": source,
        "destination": destination,
        "src_ip": translated["src_ip"],
        "dst_ip": translated["dst_ip"],
        "path": new_path,
        "total_cost": result["total_cost"],
        "hops": result["hops"],
        "route_key": ctrl_payload["route_key"],
        "flow_hops": translated["hops"],
        "status": "active",
    }
    topology_manager.set_active_route(
        source=source,
        destination=destination,
        path=new_path,
        total_cost=result["total_cost"],
        hops=result["hops"],
        status="active",
    )
    _record_live_event(
        "live_route_rerouted",
        f"Live OpenFlow route rerouted after {reason} in {reroute_time_ms} ms: {' -> '.join(new_path)}.",
        source=source,
        destination=destination,
        previous_path=previous_path,
        previous_cost=previous_cost,
        new_path=new_path,
        new_cost=result["total_cost"],
        hops=result["hops"],
        reroute_time_ms=reroute_time_ms,
        reason=reason,
        **trigger_details,
    )
    return {
        "rerouted": True,
        "route_lost": False,
        "previous_path": previous_path,
        "active_route": _live_state["active_route"],
        "hops": translated["hops"],
        "reroute_time_ms": reroute_time_ms,
        "reroute_count": _live_state["reroute_count"],
    }


def _get_loopback_url(env_var, default_url, label):
    raw = os.environ.get(env_var, default_url).strip()
    parsed = urlparse(raw)
    if parsed.scheme != "http" or parsed.hostname not in ALLOWED_LOOPBACK_HOSTS:
        raise ValueError(
            f"{label} must be an http:// loopback URL (127.0.0.1 or localhost)"
        )
    return raw.rstrip("/")


def _load_token(env_var, file_env_var, default_path):
    env_token = os.environ.get(env_var, "").strip()
    if env_token:
        return env_token

    token_file_env = os.environ.get(file_env_var, "").strip()
    token_path = Path(token_file_env).expanduser() if token_file_env else default_path
    if token_path.is_file():
        content = token_path.read_text(encoding="utf-8").strip()
        if content:
            return content

    return None


def _http_json_request(
    base_url,
    path,
    token_header,
    token,
    method="GET",
    payload=None,
    timeout=25,
):
    headers = {token_header: token}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        f"{base_url}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _call_bridge(path, method="GET", payload=None, timeout=25):
    bridge_url = _get_loopback_url(
        "MININET_BRIDGE_URL", DEFAULT_BRIDGE_URL, "MININET_BRIDGE_URL"
    )
    token = _load_token(
        "MININET_BRIDGE_TOKEN",
        "MININET_BRIDGE_TOKEN_FILE",
        DEFAULT_BRIDGE_TOKEN_FILE,
    )
    if not token:
        return 503, {
            "available": False,
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "state": "auth_unconfigured",
            "error": (
                "Mininet bridge token not found. Start the bridge first with "
                "./integration/start_mininet_service.sh."
            ),
        }

    try:
        return _http_json_request(
            bridge_url,
            path,
            BRIDGE_TOKEN_HEADER,
            token,
            method=method,
            payload=payload,
            timeout=timeout,
        )
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw_err)
        except json.JSONDecodeError:
            body = {"error": raw_err or f"Bridge returned HTTP {err.code}"}
        return err.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, {
            "available": False,
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "state": "bridge_offline",
            "running": False,
            "error": (
                f"Mininet bridge is not reachable at {bridge_url}. "
                "Start it with ./integration/start_mininet_service.sh."
            ),
            "details": str(exc),
        }


def _call_controller(path, method="GET", payload=None, timeout=15):
    ctrl_url = _get_loopback_url(
        "OSKEN_CONTROLLER_URL", DEFAULT_CONTROLLER_URL, "OSKEN_CONTROLLER_URL"
    )
    token = _load_token(
        "OSKEN_CONTROLLER_TOKEN",
        "OSKEN_CONTROLLER_TOKEN_FILE",
        DEFAULT_CONTROLLER_TOKEN_FILE,
    )
    if not token:
        return 503, {
            "error": (
                "OS-Ken control API token not found. Start the controller with "
                "./integration/start_controller.sh."
            ),
        }

    try:
        return _http_json_request(
            ctrl_url,
            path,
            CONTROLLER_TOKEN_HEADER,
            token,
            method=method,
            payload=payload,
            timeout=timeout,
        )
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw_err)
        except json.JSONDecodeError:
            body = {"error": raw_err or f"Controller returned HTTP {err.code}"}
        return err.code, body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, {
            "error": (
                f"OS-Ken control API is not reachable at {ctrl_url}. "
                "Start it with ./integration/start_controller.sh."
            ),
            "details": str(exc),
        }


def translate_path_to_hops(path, mgr, bridge_status):
    """Validate a path against saved topology and translate to OVS (dpid, port) hops."""
    if not isinstance(path, list) or len(path) < 3:
        raise ValueError(
            "Live route must contain at least 3 nodes (source host -> switch(es) -> destination host)"
        )

    if len(set(path)) != len(path):
        raise ValueError("Route path must not contain duplicate nodes (loops)")

    src_id = path[0]
    dst_id = path[-1]
    src_node = mgr.get_node(src_id)
    dst_node = mgr.get_node(dst_id)

    if src_node is None or dst_node is None:
        raise ValueError("Source or destination node not found in saved topology")
    if src_node["type"] not in topology_manager.ENDPOINT_TYPES or dst_node["type"] not in topology_manager.ENDPOINT_TYPES:
        raise ValueError("Live Mininet routes must start and end at host or server nodes")
    if src_node["status"] != "up" or dst_node["status"] != "up":
        raise ValueError("Source and destination hosts must be up")

    total_cost = 0
    for idx in range(len(path) - 1):
        u = path[idx]
        v = path[idx + 1]
        if 0 < idx < len(path) - 1:
            mid = mgr.get_node(u)
            if mid is None:
                raise ValueError(f"Switch '{u}' not found in saved topology")
            if mid["type"] != "switch":
                raise ValueError(
                    f"Intermediate node '{u}' is '{mid['type']}'; live Mininet "
                    "only supports switch hops"
                )
            if mid["status"] != "up":
                raise ValueError(f"Switch '{u}' is currently down")

        link = mgr.get_link(u, v)
        if link is None:
            raise ValueError(f"No link exists between '{u}' and '{v}' in saved topology")
        if link["status"] != "up":
            raise ValueError(f"Link between '{u}' and '{v}' is currently down")
        total_cost += link["weight"]

    # Validate last switch before destination host (idx == len(path) - 2)
    last_sw_id = path[-2]
    last_sw = mgr.get_node(last_sw_id)
    if last_sw is None or last_sw["type"] != "switch":
        raise ValueError(
            f"Intermediate node '{last_sw_id}' must be a switch"
        )
    if last_sw["status"] != "up":
        raise ValueError(f"Switch '{last_sw_id}' is currently down")

    live_hosts = {h["id"]: h for h in bridge_status.get("hosts", [])}
    live_switches = {s["id"]: s for s in bridge_status.get("switches", [])}

    src_live = live_hosts.get(src_id)
    dst_live = live_hosts.get(dst_id)
    if not src_live or not dst_live:
        raise ValueError(
            "Source or destination host is not deployed in the running Mininet network"
        )

    if not src_live.get("switch_port") or not dst_live.get("switch_port"):
        raise ValueError("Live Mininet host attachment port information is missing")

    # Build directional port lookup between switches from Phase 5A inter_switch_links
    sw_ports = {}
    for isl in bridge_status.get("inter_switch_links", []):
        s_id = isl["source_id"]
        t_id = isl["target_id"]
        sw_ports[(s_id, t_id)] = isl["source_port"]
        sw_ports[(t_id, s_id)] = isl["target_port"]

    hops = []
    for idx in range(1, len(path) - 1):
        curr_sw_id = path[idx]
        prev_id = path[idx - 1]
        next_id = path[idx + 1]

        sw_live = live_switches.get(curr_sw_id)
        if not sw_live:
            raise ValueError(
                f"Switch '{curr_sw_id}' is not deployed in the running Mininet network"
            )

        if idx == 1:
            if src_live.get("switch_id") != curr_sw_id:
                raise ValueError(
                    f"Host '{src_id}' is attached to '{src_live.get('switch_id')}', "
                    f"not '{curr_sw_id}'"
                )
            reverse_port = src_live["switch_port"]
        else:
            reverse_port = sw_ports.get((curr_sw_id, prev_id))
            if not reverse_port:
                raise ValueError(
                    f"Missing live OVS port between switches '{curr_sw_id}' and '{prev_id}'"
                )

        if idx == len(path) - 2:
            if dst_live.get("switch_id") != curr_sw_id:
                raise ValueError(
                    f"Host '{dst_id}' is attached to '{dst_live.get('switch_id')}', "
                    f"not '{curr_sw_id}'"
                )
            forward_port = dst_live["switch_port"]
        else:
            forward_port = sw_ports.get((curr_sw_id, next_id))
            if not forward_port:
                raise ValueError(
                    f"Missing live OVS port between switches '{curr_sw_id}' and '{next_id}'"
                )

        hops.append({
            "switch_id": curr_sw_id,
            "mn_name": sw_live["mn_name"],
            "dpid": sw_live["dpid"],
            "forward_port": forward_port,
            "reverse_port": reverse_port,
        })

    return {
        "src_ip": src_live["ip"],
        "dst_ip": dst_live["ip"],
        "src_mac": src_live["mac"],
        "dst_mac": dst_live["mac"],
        "total_cost": total_cost,
        "hops": hops,
    }


@live_api.route("/api/live/status", methods=["GET"])
def get_live_status():
    try:
        status_code, body = _call_bridge("/status", method="GET", timeout=3)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 200

    if status_code == 401:
        return jsonify({
            "available": False,
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "state": "unauthorized",
            "running": False,
            "error": (
                "Bridge authentication failed. Ensure Flask and "
                "integration/start_mininet_service.sh use the same token."
            ),
        }), 502

    return jsonify(body), status_code


@live_api.route("/api/live/start", methods=["POST"])
def start_live_network():
    data = request.get_json(silent=True)
    if data is not None and not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    if data and ("nodes" in data or "links" in data or "edges" in data):
        topology_payload = data
    else:
        topology_payload = topology_manager.get_topology()

    if not topology_payload.get("nodes"):
        return jsonify({
            "error": "No saved topology found. Save a topology before starting live Mininet."
        }), 400

    try:
        status_code, body = _call_bridge(
            "/start",
            method="POST",
            payload=topology_payload,
            timeout=30,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 503

    if status_code == 200:
        reset_live_state()

    return jsonify(body), status_code


@live_api.route("/api/live/stop", methods=["POST"])
def stop_live_network():
    try:
        status_code, body = _call_bridge("/stop", method="POST", timeout=20)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 503

    # Best-effort clear of explicit path flows on OS-Ken (OS-Ken keeps running).
    if status_code == 200:
        reset_live_state()
        try:
            _call_controller("/routes/clear", method="POST", payload={}, timeout=3)
        except ValueError:
            pass

    return jsonify(body), status_code


@live_api.route("/api/live/verify", methods=["POST"])
def verify_live_network():
    try:
        status_code, body = _call_bridge("/verify", method="POST", timeout=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 503
    return jsonify(body), status_code


@live_api.route("/api/live/install-route", methods=["POST"])
def install_live_route():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    source = data.get("source")
    destination = data.get("destination")
    path = data.get("path")

    if path is None:
        if (
            not isinstance(source, str)
            or not source.strip()
            or not isinstance(destination, str)
            or not destination.strip()
        ):
            return jsonify({
                "error": "Provide either 'path' or both 'source' and 'destination'"
            }), 400
        engine = RoutingEngine(topology_manager.get_active_graph())
        route_res = engine.find_shortest_path(source, destination)
        if "error" in route_res:
            return jsonify(route_res), 404
        path = route_res["path"]
    else:
        source = source or path[0]
        destination = destination or path[-1]

    try:
        bridge_code, bridge_status = _call_bridge("/status", method="GET", timeout=5)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if bridge_code is None:
        return jsonify(bridge_status), 503
    if bridge_code != 200:
        return jsonify(bridge_status), bridge_code
    if not bridge_status.get("running"):
        return jsonify({
            "error": "Live Mininet network is not running. Start it before installing routes."
        }), 409

    try:
        translated = translate_path_to_hops(path, topology_manager, bridge_status)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    ctrl_payload = {
        "route_key": f"{translated['src_ip']}->{translated['dst_ip']}",
        "src_ip": translated["src_ip"],
        "dst_ip": translated["dst_ip"],
        "src_mac": translated["src_mac"],
        "dst_mac": translated["dst_mac"],
        "hops": [
            {
                "dpid": hop["dpid"],
                "forward_port": hop["forward_port"],
                "reverse_port": hop["reverse_port"],
            }
            for hop in translated["hops"]
        ],
    }

    try:
        ctrl_code, ctrl_body = _call_controller(
            "/routes/install",
            method="POST",
            payload=ctrl_payload,
            timeout=15,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if ctrl_code is None:
        return jsonify(ctrl_body), 503
    if ctrl_code != 200:
        return jsonify(ctrl_body), ctrl_code

    topology_manager.set_active_route(
        source=path[0],
        destination=path[-1],
        path=path,
        total_cost=translated["total_cost"],
        hops=len(path) - 1,
        status="active",
    )
    _live_state["previous_route"] = (
        dict(_live_state["active_route"]) if _live_state["active_route"] else None
    )
    _live_state["active_route"] = {
        "source": path[0],
        "destination": path[-1],
        "src_ip": translated["src_ip"],
        "dst_ip": translated["dst_ip"],
        "path": list(path),
        "total_cost": translated["total_cost"],
        "hops": len(path) - 1,
        "route_key": ctrl_body.get("route_key"),
        "flow_hops": translated["hops"],
        "status": "active",
    }
    _record_live_event(
        "live_route_installed",
        f"Installed live OpenFlow 1.3 route: {' -> '.join(path)}.",
        source=path[0],
        destination=path[-1],
        path=list(path),
        total_cost=translated["total_cost"],
        replaced=ctrl_body.get("replaced", False),
    )

    return jsonify({
        "status": "installed",
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "route_key": ctrl_body.get("route_key"),
        "source": path[0],
        "destination": path[-1],
        "src_ip": translated["src_ip"],
        "dst_ip": translated["dst_ip"],
        "path": path,
        "total_cost": translated["total_cost"],
        "replaced": ctrl_body.get("replaced", False),
        "hops": translated["hops"],
        "message": (
            f"Installed OpenFlow 1.3 rules on {len(translated['hops'])} switch(es) "
            f"for {path[0]} ({translated['src_ip']}) <-> {path[-1]} ({translated['dst_ip']})."
        ),
    })


@live_api.route("/api/live/ping-pair", methods=["POST"])
def ping_live_pair():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    source = data.get("source")
    destination = data.get("destination")
    count = data.get("count", 4)

    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(destination, str)
        or not destination.strip()
    ):
        return jsonify({"error": "Valid 'source' and 'destination' host IDs are required"}), 400

    src_node = topology_manager.get_node(source)
    dst_node = topology_manager.get_node(destination)
    if src_node is None or dst_node is None:
        return jsonify({"error": "Source or destination node not found"}), 404
    if src_node["type"] not in topology_manager.ENDPOINT_TYPES or dst_node["type"] not in topology_manager.ENDPOINT_TYPES:
        return jsonify({"error": "Live ping requires two host or server nodes"}), 400

    try:
        status_code, body = _call_bridge(
            "/ping-pair",
            method="POST",
            payload={
                "source_id": source,
                "destination_id": destination,
                "count": count,
            },
            timeout=30,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 503

    if status_code == 200:
        active = _live_state["active_route"]
        sample = {
            "timestamp": body.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            "source": source,
            "destination": destination,
            "route_path": list(active["path"]) if active and active.get("path") else None,
            "route_label": _current_route_label(),
            "hops": active.get("hops") if active else None,
            "cost": active.get("total_cost") if active else None,
            "phase": _current_phase_tag(),
            "rtt_min_ms": body.get("rtt_min_ms"),
            "rtt_avg_ms": body.get("rtt_avg_ms"),
            "rtt_max_ms": body.get("rtt_max_ms"),
            "packet_loss_percent": body.get("packet_loss_percent"),
            "passed": body.get("passed"),
            "measurement_method": "mininet_icmp_ping",
            "is_simulated": False,
        }
        _append_bounded(_analytics_session["latency_samples"], sample)
        _append_bounded(
            _analytics_session["comparisons"],
            {
                "timestamp": sample["timestamp"],
                "kind": "latency",
                "phase": sample["phase"],
                "route_label": sample["route_label"],
                "hops": sample["hops"],
                "cost": sample["cost"],
                "rtt_avg_ms": sample["rtt_avg_ms"],
                "packet_loss_percent": sample["packet_loss_percent"],
                "throughput_mbps": None,
                "measurement_method": "mininet_icmp_ping",
            },
        )

    return jsonify(body), status_code


@live_api.route("/api/live/throughput", methods=["POST"])
def measure_live_throughput():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be a JSON object"}), 400

    source = data.get("source")
    destination = data.get("destination")
    duration = data.get("duration", 3)

    if (
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(destination, str)
        or not destination.strip()
    ):
        return jsonify({"error": "Valid 'source' and 'destination' host IDs are required"}), 400

    if isinstance(duration, bool) or not isinstance(duration, int) or not (1 <= duration <= 10):
        return jsonify({"error": "'duration' must be an integer between 1 and 10 seconds"}), 400

    src_node = topology_manager.get_node(source)
    dst_node = topology_manager.get_node(destination)
    if src_node is None or dst_node is None:
        return jsonify({"error": "Source or destination node not found"}), 404
    if src_node["type"] not in topology_manager.ENDPOINT_TYPES or dst_node["type"] not in topology_manager.ENDPOINT_TYPES:
        return jsonify({"error": "Throughput measurement requires two host or server nodes"}), 400

    try:
        status_code, body = _call_bridge(
            "/iperf-pair",
            method="POST",
            payload={
                "source_id": source,
                "destination_id": destination,
                "duration": duration,
            },
            timeout=duration + 15,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify(body), 503

    if status_code == 200:
        active = _live_state["active_route"]
        sample = {
            "timestamp": body.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            "source": source,
            "destination": destination,
            "route_path": list(active["path"]) if active and active.get("path") else None,
            "route_label": _current_route_label(),
            "hops": active.get("hops") if active else None,
            "cost": active.get("total_cost") if active else None,
            "phase": _current_phase_tag(),
            "throughput_mbps": body.get("throughput_mbps"),
            "bytes_sent": body.get("bytes_sent"),
            "bytes_received": body.get("bytes_received"),
            "retransmits": body.get("retransmits"),
            "duration_seconds": body.get("duration_seconds"),
            "measurement_method": "iperf3_tcp",
            "is_simulated": False,
        }
        _append_bounded(_analytics_session["throughput_samples"], sample)
        _append_bounded(
            _analytics_session["comparisons"],
            {
                "timestamp": sample["timestamp"],
                "kind": "throughput",
                "phase": sample["phase"],
                "route_label": sample["route_label"],
                "hops": sample["hops"],
                "cost": sample["cost"],
                "rtt_avg_ms": None,
                "packet_loss_percent": None,
                "throughput_mbps": sample["throughput_mbps"],
                "measurement_method": "iperf3_tcp",
            },
        )

    return jsonify(body), status_code


@live_api.route("/api/live/telemetry", methods=["GET"])
def get_live_telemetry():
    try:
        status_code, body = _call_bridge("/telemetry", method="GET", timeout=5)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if status_code is None:
        return jsonify({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "measurement_method": "ovs_ofctl_dump_flows",
            "running": False,
            "counters_available": False,
            "state": "bridge_offline",
            "error": body.get("error"),
            "switch_flow_counters": [],
            "total_explicit_packets": 0,
            "total_explicit_bytes": 0,
            "total_packets": 0,
            "total_bytes": 0,
        }), 200

    if status_code == 404:
        # Older bridge process without /telemetry: report honestly without faking counters.
        _, st_body = _call_bridge("/status", method="GET", timeout=3)
        return jsonify({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "measurement_method": "ovs_ofctl_dump_flows",
            "running": bool(st_body.get("running")) if isinstance(st_body, dict) else False,
            "counters_available": False,
            "error": "Running Mininet bridge predates /telemetry endpoint; restart bridge to enable live OVS counter polling.",
            "switch_flow_counters": [],
            "total_explicit_packets": 0,
            "total_explicit_bytes": 0,
            "total_packets": 0,
            "total_bytes": 0,
            "status": st_body if isinstance(st_body, dict) else None,
        }), 200

    if status_code == 200 and body.get("running") and body.get("counters_available"):
        _append_bounded(
            _analytics_session["counter_samples"],
            {
                "timestamp": body.get("timestamp"),
                "total_explicit_packets": body.get("total_explicit_packets", 0),
                "total_explicit_bytes": body.get("total_explicit_bytes", 0),
                "total_packets": body.get("total_packets", 0),
                "total_bytes": body.get("total_bytes", 0),
            },
        )

    return jsonify(body), status_code


@live_api.route("/api/live/analytics", methods=["GET"])
def get_live_analytics():
    events = list(_live_state["event_history"])
    link_failures = sum(1 for e in events if e["type"] == "live_link_failed")
    switch_failures = sum(1 for e in events if e["type"] == "live_switch_failed")
    link_restores = sum(1 for e in events if e["type"] == "live_link_restored")
    switch_restores = sum(1 for e in events if e["type"] == "live_switch_restored")
    routes_lost = sum(1 for e in events if e["type"] == "live_route_lost")

    reroute_durations = [
        item["duration_ms"] for item in _analytics_session["reroute_durations_ms"]
    ]
    avg_reroute_ms = (
        round(sum(reroute_durations) / len(reroute_durations), 2)
        if reroute_durations
        else None
    )
    last_reroute_ms = reroute_durations[-1] if reroute_durations else None

    active_route = _live_state["active_route"]
    total_switches = sum(
        1 for n in topology_manager.nodes.values() if n["type"] == "switch"
    )
    failed_switches = sum(
        1
        for n in topology_manager.nodes.values()
        if n["type"] == "switch" and n["status"] == "down"
    )
    total_links = len(topology_manager.links)
    failed_links = sum(1 for l in topology_manager.links if l["status"] == "down")

    total_elements = total_switches + total_links
    up_elements = (total_switches - failed_switches) + (total_links - failed_links)
    availability_pct = (
        round((up_elements / total_elements) * 100.0, 1)
        if total_elements > 0
        else None
    )

    lat_samples = list(_analytics_session["latency_samples"])
    valid_rtts = [
        s["rtt_avg_ms"] for s in lat_samples if s.get("rtt_avg_ms") is not None
    ]
    avg_latency_ms = (
        round(sum(valid_rtts) / len(valid_rtts), 3) if valid_rtts else None
    )

    tp_samples = list(_analytics_session["throughput_samples"])
    valid_tps = [
        s["throughput_mbps"] for s in tp_samples if s.get("throughput_mbps") is not None
    ]
    avg_throughput_mbps = (
        round(sum(valid_tps) / len(valid_tps), 2) if valid_tps else None
    )

    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "session_id": _analytics_session["session_id"],
        "session_started_at": _analytics_session["started_at"],
        "measurement_methods": {
            "latency": "mininet_icmp_ping",
            "throughput": "iperf3_tcp",
            "packet_and_byte_counters": "ovs_ofctl_dump_flows",
            "reroute_time": "controller_api_wall_time_ms",
            "availability": "topology_up_element_ratio",
        },
        "summary": {
            "availability_percent": availability_pct,
            "total_switches": total_switches,
            "failed_switches": failed_switches,
            "total_links": total_links,
            "failed_links": failed_links,
            "link_failures": link_failures,
            "switch_failures": switch_failures,
            "link_restores": link_restores,
            "switch_restores": switch_restores,
            "routes_lost": routes_lost,
            "reroute_count": _live_state["reroute_count"],
            "avg_reroute_time_ms": avg_reroute_ms,
            "last_reroute_time_ms": last_reroute_ms,
            "avg_latency_ms": avg_latency_ms,
            "avg_throughput_mbps": avg_throughput_mbps,
            "current_hops": active_route.get("hops") if active_route else None,
            "current_cost": active_route.get("total_cost") if active_route else None,
            "route_status": active_route.get("status") if active_route else "none",
        },
        "latency_samples": lat_samples,
        "throughput_samples": tp_samples,
        "counter_samples": list(_analytics_session["counter_samples"]),
        "reroute_durations": list(_analytics_session["reroute_durations_ms"]),
        "comparisons": list(_analytics_session["comparisons"]),
        "event_history": events,
    })


@live_api.route("/api/live/analytics/reset", methods=["POST"])
def reset_live_analytics():
    reset_analytics_session()
    return jsonify({
        "status": "reset",
        "session_id": _analytics_session["session_id"],
        "session_started_at": _analytics_session["started_at"],
    })


@live_api.route("/api/live/flows", methods=["GET"])
def get_live_flows():
    try:
        ctrl_code, ctrl_body = _call_controller("/flows", method="GET", timeout=10)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if ctrl_code is None:
        return jsonify(ctrl_body), 503

    return jsonify(ctrl_body), ctrl_code


@live_api.route("/api/live/metrics", methods=["GET"])
def get_live_metrics():
    active = _live_state["active_route"]
    prev = _live_state["previous_route"]
    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "active_route": list(active["path"]) if active and active.get("path") else None,
        "route_status": active["status"] if active else "none",
        "source": active["source"] if active else None,
        "destination": active["destination"] if active else None,
        "total_cost": active["total_cost"] if active else None,
        "hops": active["hops"] if active else None,
        "previous_route": list(prev["path"]) if prev and prev.get("path") else None,
        "reroute_count": _live_state["reroute_count"],
        "event_history": list(_live_state["event_history"]),
    })


def _parse_live_link_request():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, None, (jsonify({"error": "Request body must be a JSON object"}), 400)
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


def _parse_live_switch_request():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "Request body must be a JSON object"}), 400)
    switch_id = data.get("switch_id")
    if not isinstance(switch_id, str) or not switch_id.strip():
        return None, (jsonify({"error": "A valid 'switch_id' is required"}), 400)
    return switch_id, None


@live_api.route("/api/live/fail-link", methods=["POST"])
def fail_live_link():
    source, target, err = _parse_live_link_request()
    if err:
        return err

    if topology_manager.get_link(source, target) is None:
        return jsonify({
            "error": f"Link between '{source}' and '{target}' not found in saved topology"
        }), 404

    try:
        bridge_code, bridge_body = _call_bridge(
            "/fail-link",
            method="POST",
            payload={"source": source, "target": target},
            timeout=15,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if bridge_code is None:
        return jsonify(bridge_body), 503
    if bridge_code != 200:
        return jsonify(bridge_body), bridge_code

    topology_manager.set_link_status(source, target, "down")
    if bridge_body.get("changed"):
        _record_live_event(
            "live_link_failed",
            f"Live Mininet link '{source}' <-> '{target}' went down.",
            link_source=source,
            link_target=target,
        )

    active = _live_state["active_route"]
    affected = active and _is_link_on_path(active.get("path"), source, target)

    reroute_info = {
        "rerouted": False,
        "route_lost": False,
        "previous_path": None,
        "active_route": active,
    }
    if affected:
        try:
            reroute_info = _perform_live_reroute(
                reason=f"live link failure ({source} <-> {target})",
                trigger_details={"link_source": source, "link_target": target},
            )
        except (ValueError, RuntimeError) as exc:
            return jsonify({
                "error": f"Link failed in Mininet, but automatic rerouting failed: {exc}",
                "link": bridge_body.get("link"),
                "is_simulated": False,
                "metrics_source": "mininet_live",
            }), 500

    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "message": bridge_body.get("message"),
        "link": bridge_body.get("link"),
        "rerouted": reroute_info["rerouted"],
        "route_lost": reroute_info["route_lost"],
        "previous_path": reroute_info["previous_path"],
        "active_route": reroute_info["active_route"],
        "reroute_count": _live_state["reroute_count"],
        "error": reroute_info.get("error"),
    })


@live_api.route("/api/live/restore-link", methods=["POST"])
def restore_live_link():
    source, target, err = _parse_live_link_request()
    if err:
        return err

    if topology_manager.get_link(source, target) is None:
        return jsonify({
            "error": f"Link between '{source}' and '{target}' not found in saved topology"
        }), 404

    try:
        bridge_code, bridge_body = _call_bridge(
            "/restore-link",
            method="POST",
            payload={"source": source, "target": target},
            timeout=15,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if bridge_code is None:
        return jsonify(bridge_body), 503
    if bridge_code != 200:
        return jsonify(bridge_body), bridge_code

    topology_manager.set_link_status(source, target, "up")
    if bridge_body.get("changed"):
        _record_live_event(
            "live_link_restored",
            f"Live Mininet link '{source}' <-> '{target}' was restored.",
            link_source=source,
            link_target=target,
        )

    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "message": bridge_body.get("message"),
        "link": bridge_body.get("link"),
        "reroute_count": _live_state["reroute_count"],
    })


@live_api.route("/api/live/fail-switch", methods=["POST"])
def fail_live_switch():
    switch_id, err = _parse_live_switch_request()
    if err:
        return err

    node = topology_manager.get_node(switch_id)
    if node is None:
        return jsonify({"error": f"Switch '{switch_id}' not found in saved topology"}), 404
    if node["type"] != "switch":
        return jsonify({
            "error": f"Node '{switch_id}' is a '{node['type']}', not a switch"
        }), 400

    try:
        bridge_code, bridge_body = _call_bridge(
            "/fail-switch",
            method="POST",
            payload={"switch_id": switch_id},
            timeout=20,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if bridge_code is None:
        return jsonify(bridge_body), 503
    if bridge_code != 200:
        return jsonify(bridge_body), bridge_code

    topology_manager.set_switch_status(switch_id, "down")
    if bridge_body.get("changed"):
        _record_live_event(
            "live_switch_failed",
            f"Live OVS switch '{switch_id}' failed and disconnected from OS-Ken.",
            switch_id=switch_id,
        )

    active = _live_state["active_route"]
    affected = active and active.get("path") and switch_id in active["path"]

    reroute_info = {
        "rerouted": False,
        "route_lost": False,
        "previous_path": None,
        "active_route": active,
    }
    if affected:
        try:
            reroute_info = _perform_live_reroute(
                reason=f"live switch failure ({switch_id})",
                trigger_details={"switch_id": switch_id},
            )
        except (ValueError, RuntimeError) as exc:
            return jsonify({
                "error": f"Switch failed in Mininet, but automatic rerouting failed: {exc}",
                "switch": bridge_body.get("switch"),
                "is_simulated": False,
                "metrics_source": "mininet_live",
            }), 500

    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "message": bridge_body.get("message"),
        "switch": bridge_body.get("switch"),
        "rerouted": reroute_info["rerouted"],
        "route_lost": reroute_info["route_lost"],
        "previous_path": reroute_info["previous_path"],
        "active_route": reroute_info["active_route"],
        "reroute_count": _live_state["reroute_count"],
        "error": reroute_info.get("error"),
    })


@live_api.route("/api/live/restore-switch", methods=["POST"])
def restore_live_switch():
    switch_id, err = _parse_live_switch_request()
    if err:
        return err

    node = topology_manager.get_node(switch_id)
    if node is None:
        return jsonify({"error": f"Switch '{switch_id}' not found in saved topology"}), 404
    if node["type"] != "switch":
        return jsonify({
            "error": f"Node '{switch_id}' is a '{node['type']}', not a switch"
        }), 400

    try:
        bridge_code, bridge_body = _call_bridge(
            "/restore-switch",
            method="POST",
            payload={"switch_id": switch_id},
            timeout=20,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 500

    if bridge_code is None:
        return jsonify(bridge_body), 503
    if bridge_code != 200:
        return jsonify(bridge_body), bridge_code

    topology_manager.set_switch_status(switch_id, "up")
    if bridge_body.get("changed"):
        _record_live_event(
            "live_switch_restored",
            f"Live OVS switch '{switch_id}' restored and reconnected to OS-Ken.",
            switch_id=switch_id,
        )

    return jsonify({
        "is_simulated": False,
        "metrics_source": "mininet_live",
        "message": bridge_body.get("message"),
        "switch": bridge_body.get("switch"),
        "reroute_count": _live_state["reroute_count"],
    })
