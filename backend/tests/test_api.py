import unittest

from backend.app import app
from backend.controllers.topology_controller import topology_manager


class TopologyApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        topology_manager.clear()

    def tearDown(self):
        topology_manager.clear()

    @staticmethod
    def topology(nodes=None, edges=None):
        return {
            "nodes": nodes if nodes is not None else [
                {"id": "host-a", "type": "host", "label": "Host A"},
                {"id": "switch-a", "type": "switch", "label": "Switch A"},
                {"id": "host-b", "type": "host", "label": "Host B"},
            ],
            "edges": edges if edges is not None else [
                {"source": "host-a", "target": "switch-a", "weight": 2},
                {"source": "switch-a", "target": "host-b", "weight": 3},
            ],
        }

    def test_saving_topology_calculates_weighted_shortest_and_alternative_paths(self):
        nodes = [
            {"id": "host-a", "type": "host", "label": "Host A"},
            {"id": "switch-a", "type": "switch", "label": "Switch A"},
            {"id": "switch-b", "type": "switch", "label": "Switch B"},
            {"id": "host-b", "type": "host", "label": "Host B"},
        ]
        edges = [
            {"source": "host-a", "target": "switch-a", "weight": 1},
            {"source": "switch-a", "target": "host-b", "weight": 2},
            {"source": "host-a", "target": "switch-b", "weight": 2},
            {"source": "switch-b", "target": "host-b", "weight": 2},
            {"source": "switch-a", "target": "switch-b", "weight": 5},
        ]

        saved = self.client.post(
            "/api/topology",
            json=self.topology(nodes, edges),
        )
        shortest = self.client.post(
            "/api/route",
            json={"source": "host-a", "destination": "host-b"},
        )
        alternatives = self.client.post(
            "/api/routes",
            json={"source": "host-a", "destination": "host-b"},
        )

        self.assertEqual(saved.status_code, 200)
        self.assertEqual(shortest.status_code, 200)
        self.assertEqual(shortest.json["path"], ["host-a", "switch-a", "host-b"])
        self.assertEqual(shortest.json["total_cost"], 3)
        self.assertEqual(shortest.json["hops"], 2)
        self.assertEqual(alternatives.status_code, 200)
        self.assertEqual(len(alternatives.json["routes"]), 4)

    def test_topology_validation_rejects_invalid_nodes_without_replacing_current_topology(self):
        self.client.post("/api/topology", json=self.topology())
        original = self.client.get("/api/topology").json

        invalid_nodes = [
            [{"id": "", "type": "host", "label": "Empty id"}],
            [{"id": "n1", "type": "unknown", "label": "Unknown type"}],
            [{"id": "n1", "type": [], "label": "Non-string type"}],
            [
                {"id": "n1", "type": "host", "label": "One"},
                {"id": "n1", "type": "switch", "label": "Duplicate"},
            ],
            [{"id": "n1", "type": "host", "label": ""}],
            [
                {"id": f"host-{index}", "type": "host", "label": f"Host {index}"}
                for index in range(41)
            ],
        ]

        for nodes in invalid_nodes:
            with self.subTest(nodes=nodes[:2]):
                response = self.client.post(
                    "/api/topology",
                    json={"nodes": nodes, "edges": []},
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json)
                self.assertEqual(self.client.get("/api/topology").json, original)

    def test_topology_validation_rejects_invalid_links_and_weights_atomically(self):
        self.client.post("/api/topology", json=self.topology())
        original = self.client.get("/api/topology").json
        nodes = self.topology()["nodes"]
        invalid_edges = [
            [{"source": "host-a", "target": "missing", "weight": 1}],
            [{"source": ["host-a"], "target": "switch-a", "weight": 1}],
            [{"source": "host-a", "target": "host-a", "weight": 1}],
            [
                {"source": "host-a", "target": "switch-a", "weight": 1},
                {"source": "switch-a", "target": "host-a", "weight": 2},
            ],
            *[
                [{"source": "host-a", "target": "switch-a", "weight": weight}]
                for weight in (
                    0,
                    -1,
                    float("inf"),
                    float("nan"),
                    True,
                    "2",
                    10**400,
                )
            ],
        ]

        for edges in invalid_edges:
            with self.subTest(edges=edges):
                response = self.client.post(
                    "/api/topology",
                    json={"nodes": nodes, "edges": edges},
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json)
                self.assertEqual(self.client.get("/api/topology").json, original)

    def test_invalid_or_missing_json_body_returns_bad_request(self):
        missing = self.client.post("/api/topology")
        malformed = self.client.post(
            "/api/topology",
            data="{",
            content_type="application/json",
        )

        self.assertEqual(missing.status_code, 400)
        self.assertEqual(malformed.status_code, 400)

    def test_alternative_paths_are_limited_to_five(self):
        nodes = [
            {"id": "source", "type": "host", "label": "Source"},
            {"id": "destination", "type": "host", "label": "Destination"},
        ]
        edges = []

        for index in range(6):
            node_id = f"switch-{index}"
            nodes.append({
                "id": node_id,
                "type": "switch",
                "label": f"Switch {index}",
            })
            edges.extend([
                {"source": "source", "target": node_id, "weight": 1},
                {"source": node_id, "target": "destination", "weight": 1},
            ])

        self.client.post(
            "/api/topology",
            json=self.topology(nodes, edges),
        )
        response = self.client.post(
            "/api/routes",
            json={"source": "source", "destination": "destination"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["routes"]), 5)


if __name__ == "__main__":
    unittest.main()
