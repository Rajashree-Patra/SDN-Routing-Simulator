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

    def test_server_firewall_types_and_non_transit_endpoints(self):
        # Host-1 connects to switch-1; host-3 connects to switch-1 and switch-2
        # with cheap weight, but routing must NOT transit through host-3.
        nodes = [
            {"id": "host-1", "type": "host", "label": "Host 1"},
            {"id": "switch-1", "type": "switch", "label": "Switch 1"},
            {"id": "host-3", "type": "host", "label": "Transit Trap Host"},
            {"id": "firewall-1", "type": "firewall", "label": "Firewall 1"},
            {"id": "switch-2", "type": "switch", "label": "Switch 2"},
            {"id": "server-1", "type": "server", "label": "Server 1"},
        ]
        edges = [
            {"source": "host-1", "target": "switch-1", "weight": 1},
            {"source": "switch-1", "target": "host-3", "weight": 1},
            {"source": "host-3", "target": "switch-2", "weight": 1},
            {"source": "switch-1", "target": "firewall-1", "weight": 3},
            {"source": "firewall-1", "target": "switch-2", "weight": 3},
            {"source": "switch-2", "target": "server-1", "weight": 1},
        ]
        saved = self.client.post("/api/topology", json=self.topology(nodes, edges))
        self.assertEqual(saved.status_code, 200)

        res = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "server-1"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json["path"],
            ["host-1", "switch-1", "firewall-1", "switch-2", "server-1"],
        )
        self.assertEqual(res.json["total_cost"], 8)

    def test_disconnected_and_30_node_scalable_topologies(self):
        # Disconnected topology returns 404 cleanly
        self.client.post(
            "/api/topology",
            json=self.topology(
                nodes=[
                    {"id": "host-1", "type": "host", "label": "Host 1"},
                    {"id": "host-2", "type": "host", "label": "Host 2"},
                ],
                edges=[],
            ),
        )
        no_path = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.assertEqual(no_path.status_code, 404)

        # Progressive 30-node linear + mesh topology
        nodes = [
            {"id": f"switch-{i}", "type": "switch", "label": f"Switch {i}"}
            for i in range(1, 11)
        ] + [
            {"id": f"host-{i}", "type": "host", "label": f"Host {i}"}
            for i in range(1, 21)
        ]
        edges = [
            {"source": f"switch-{i}", "target": f"switch-{i + 1}", "weight": 2}
            for i in range(1, 10)
        ] + [
            {"source": "switch-1", "target": "switch-10", "weight": 50},
            *[
                {"source": f"host-{i}", "target": f"switch-{(i - 1) % 10 + 1}", "weight": 1}
                for i in range(1, 21)
            ],
        ]
        saved = self.client.post("/api/topology", json=self.topology(nodes, edges))
        self.assertEqual(saved.status_code, 200)
        res = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-10"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json["path"]), 12)


if __name__ == "__main__":
    unittest.main()
