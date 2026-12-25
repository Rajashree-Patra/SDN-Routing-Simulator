from itertools import islice

import networkx as nx


class RoutingEngine:

    def __init__(self, graph):
        self.graph = graph

    def find_shortest_path(self, source, destination):

        try:
            path = nx.dijkstra_path(
                self.graph,
                source,
                destination,
                weight="weight"
            )

            distance = nx.dijkstra_path_length(
                self.graph,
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

    def find_multiple_paths(self, source, destination):

        try:
            paths = islice(
                nx.shortest_simple_paths(
                    self.graph,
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
                        self.graph[path[i]][path[i + 1]].get("weight", 1)
                        for i in range(len(path) - 1)
                    ),
                    "hops": len(path) - 1
                })

            return results

        except nx.NetworkXNoPath:
            return {"error": "No path exists between the selected nodes"}

        except nx.NodeNotFound:
            return {"error": "Source or destination node not found"}