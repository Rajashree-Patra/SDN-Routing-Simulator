import math

import networkx as nx


class TopologyManager:
    MAX_NODES = 40
    NODE_TYPES = {"host", "switch", "router"}

    def __init__(self):
        self.graph = nx.Graph()
        self.nodes = {}
        self.links = []

    def add_node(self, node_id, node_type, label):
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

        if len(self.nodes) >= self.MAX_NODES:
            return False

        self.nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label
        }

        self.graph.add_node(node_id)
        return True

    def add_link(self, source, target, weight=1):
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

        if self.graph.has_edge(source, target):
            return False

        self.graph.add_edge(source, target, weight=weight)
        self.links.append({
            "source": source,
            "target": target,
            "weight": weight
        })

        return True

    def replace_topology(self, nodes, links):
        replacement = TopologyManager()

        for node in nodes:
            if not replacement.add_node(
                node["id"],
                node["type"],
                node["label"]
            ):
                return False

        for link in links:
            if not replacement.add_link(
                link["source"],
                link["target"],
                link["weight"]
            ):
                return False

        self.graph = replacement.graph
        self.nodes = replacement.nodes
        self.links = replacement.links
        return True

    def get_topology(self):
        return {
            "nodes": list(self.nodes.values()),
            "links": self.links
        }

    def clear(self):
        self.graph.clear()
        self.nodes.clear()
        self.links.clear()