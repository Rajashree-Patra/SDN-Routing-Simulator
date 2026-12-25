from itertools import islice

import networkx as nx


class RoutingEngine:

    def __init__(self, graph):
        self.graph = graph

    def _effective_graph(self, source, destination, non_transit_nodes=None):
        if not non_transit_nodes:
            return self.graph

        blocked = [
            node_id
            for node_id in non_transit_nodes
            if node_id != source and node_id != destination and node_id in self.graph
        ]
        if not blocked:
            return self.graph

        subgraph = self.graph.copy()
        subgraph.remove_nodes_from(blocked)
        return subgraph

    def find_shortest_path(self, source, destination, non_transit_nodes=None):

        try:
            graph = self._effective_graph(source, destination, non_transit_nodes)
            path = nx.dijkstra_path(
                graph,
                source,
                destination,
                weight="weight"
            )

            distance = nx.dijkstra_path_length(
                graph,
                source,
                destination,
                weight="weight"
            )

            return {
                "source": source,
                "destination": destination,
                "path": path,
                "total_cost": distance,
                "hops": len(path) - 1
            }

        except nx.NetworkXNoPath:
            return {"error": "No path exists between the selected nodes"}

        except nx.NodeNotFound:
            return {"error": "Source or destination node not found"}

    def find_multiple_paths(self, source, destination, non_transit_nodes=None):

        try:
            graph = self._effective_graph(source, destination, non_transit_nodes)
            paths = islice(
                nx.shortest_simple_paths(
                    graph,
                    source,
                    destination,
                    weight="weight"
                ),
                5
            )

            results = []

            for path in paths:
                results.append({
                    "path": path,
                    "total_cost": sum(
                        graph[path[i]][path[i + 1]].get("weight", 1)
                        for i in range(len(path) - 1)
                    ),
                    "hops": len(path) - 1
                })

            return results

        except nx.NetworkXNoPath:
            return {"error": "No path exists between the selected nodes"}

        except nx.NodeNotFound:
            return {"error": "Source or destination node not found"}