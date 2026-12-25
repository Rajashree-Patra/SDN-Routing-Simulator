from datetime import datetime, timezone
import math

import networkx as nx


class TopologyManager:
    MAX_NODES = 40
    NODE_TYPES = {"host", "server", "switch", "router", "firewall"}
    ENDPOINT_TYPES = {"host", "server"}
    VALID_STATUSES = {"up", "down"}

    def __init__(self):
        self.graph = nx.Graph()
        self.nodes = {}
        self.links = []
        self.active_route = None
        self.reroute_count = 0
        self.event_history = []
        self._reset_callbacks = []

    def register_reset_callback(self, callback):
        if callable(callback) and callback not in self._reset_callbacks:
            self._reset_callbacks.append(callback)

    def _notify_reset(self):
        for callback in self._reset_callbacks:
            callback()

    def add_node(self, node_id, node_type, label, status="up"):
        if (
            not isinstance(node_id, str)
            or not node_id.strip()
            or node_id in self.nodes
        ):
            return False

        if not isinstance(node_type, str) or node_type not in self.NODE_TYPES:
            return False

        if not isinstance(label, str) or not label.strip():
            return False

        if not isinstance(status, str) or status not in self.VALID_STATUSES:
            return False

        if len(self.nodes) >= self.MAX_NODES:
            return False

        self.nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label,
            "status": status,
        }

        self.graph.add_node(node_id)
        return True

    def add_link(self, source, target, weight=1, status="up"):
        if not isinstance(source, str) or not isinstance(target, str):
            return False

        if source not in self.nodes or target not in self.nodes:
            return False

        if source == target:
            return False

        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            return False

        try:
            is_valid_weight = math.isfinite(weight) and weight > 0
        except OverflowError:
            is_valid_weight = False

        if not is_valid_weight:
            return False

        if not isinstance(status, str) or status not in self.VALID_STATUSES:
            return False

        if self.graph.has_edge(source, target):
            return False

        self.graph.add_edge(source, target, weight=weight)
        self.links.append({
            "source": source,
            "target": target,
            "weight": weight,
            "status": status,
        })

        return True

    def replace_topology(self, nodes, links):
        replacement = TopologyManager()

        for node in nodes:
            if not replacement.add_node(
                node["id"],
                node["type"],
                node["label"],
                node.get("status", "up"),
            ):
                return False

        for link in links:
            if not replacement.add_link(
                link["source"],
                link["target"],
                link["weight"],
                link.get("status", "up"),
            ):
                return False

        self.graph = replacement.graph
        self.nodes = replacement.nodes
        self.links = replacement.links
        self.active_route = None
        self.reroute_count = 0
        self.event_history = []
        self._notify_reset()
        return True

    def get_node(self, node_id):
        return self.nodes.get(node_id)

    def get_link(self, source, target):
        target_pair = frozenset((source, target))
        for link in self.links:
            if frozenset((link["source"], link["target"])) == target_pair:
                return link
        return None

    def set_link_status(self, source, target, status):
        if status not in self.VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")

        link = self.get_link(source, target)
        if link is None:
            return False, None

        changed = link["status"] != status
        link["status"] = status
        return changed, dict(link)

    def set_switch_status(self, switch_id, status):
        if status not in self.VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")

        node = self.get_node(switch_id)
        if node is None:
            return False, None

        if node["type"] != "switch":
            raise ValueError(f"Node '{switch_id}' is not a switch")

        changed = node["status"] != status
        node["status"] = status
        return changed, dict(node)

    def get_active_graph(self):
        active_graph = nx.Graph()

        for node_id, node in self.nodes.items():
            if node["status"] == "up":
                active_graph.add_node(node_id)

        for link in self.links:
            source = link["source"]
            target = link["target"]
            if (
                link["status"] == "up"
                and source in active_graph
                and target in active_graph
            ):
                active_graph.add_edge(source, target, weight=link["weight"])

        return active_graph

    def set_active_route(
        self,
        source,
        destination,
        path,
        total_cost,
        hops,
        status="active",
    ):
        self.active_route = {
            "source": source,
            "destination": destination,
            "path": list(path) if path is not None else None,
            "total_cost": total_cost,
            "hops": hops,
            "status": status,
        }

    def clear_active_route(self):
        self.active_route = None

    def is_link_on_active_route(self, source, target):
        if not self.active_route or not self.active_route.get("path"):
            return False

        path = self.active_route["path"]
        target_pair = frozenset((source, target))

        return any(
            frozenset((path[i], path[i + 1])) == target_pair
            for i in range(len(path) - 1)
        )

    def is_node_on_active_route(self, node_id):
        if not self.active_route or not self.active_route.get("path"):
            return False

        return node_id in self.active_route["path"]

    def increment_reroute_count(self):
        self.reroute_count += 1

    def record_event(self, event_type, message, **details):
        event = {
            "id": len(self.event_history) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "message": message,
            "simulated": True,
            **details,
        }
        self.event_history.append(event)
        return event

    def get_metrics(self):
        switches = [
            node for node in self.nodes.values() if node["type"] == "switch"
        ]
        failed_switches = [
            node["id"] for node in switches if node["status"] == "down"
        ]
        failed_links = [
            {"source": link["source"], "target": link["target"]}
            for link in self.links
            if link["status"] == "down"
        ]

        active = self.active_route

        return {
            "is_simulated": True,
            "metrics_source": "graph_simulation",
            "active_route": list(active["path"]) if active and active["path"] is not None else None,
            "route_status": active["status"] if active else "none",
            "source": active["source"] if active else None,
            "destination": active["destination"] if active else None,
            "total_cost": active["total_cost"] if active else None,
            "hops": active["hops"] if active else None,
            "reroute_count": self.reroute_count,
            "event_history": list(self.event_history),
            "topology_summary": {
                "total_nodes": len(self.nodes),
                "total_switches": len(switches),
                "failed_switches": failed_switches,
                "failed_switch_count": len(failed_switches),
                "total_links": len(self.links),
                "failed_links": failed_links,
                "failed_link_count": len(failed_links),
            },
        }

    def get_topology(self):
        return {
            "nodes": [dict(node) for node in self.nodes.values()],
            "links": [dict(link) for link in self.links],
        }

    def clear(self):
        self.graph.clear()
        self.nodes.clear()
        self.links.clear()
        self.active_route = None
        self.reroute_count = 0
        self.event_history.clear()
        self._notify_reset()