import networkx as nx


class TopologyManager:
    def __init__(self):
        self.graph = nx.Graph()
        self.nodes = {}
        self.links = []

    def add_node(self, node_id, node_type, label):
        if node_id in self.nodes:
            return False

        if len(self.nodes) >= 40:
            return False

        self.nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "label": label
        }

        self.graph.add_node(node_id)
        return True

    def add_link(self, source, target, weight=1):
        if source not in self.nodes or target not in self.nodes:
            return False

        if source == target:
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

    def get_topology(self):
        return {
            "nodes": list(self.nodes.values()),
            "links": self.links
        }

    def clear(self):
        self.graph.clear()
        self.nodes.clear()
        self.links.clear()