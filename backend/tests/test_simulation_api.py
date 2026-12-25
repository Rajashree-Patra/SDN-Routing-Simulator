import unittest

from backend.app import app
from backend.controllers.topology_controller import topology_manager


class SimulationApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        topology_manager.clear()

    def tearDown(self):
        topology_manager.clear()

    def _save_diamond_topology(self):
        payload = {
            "nodes": [
                {"id": "host-1", "type": "host", "label": "Host 1"},
                {"id": "switch-1", "type": "switch", "label": "Switch 1"},
                {"id": "switch-2", "type": "switch", "label": "Switch 2"},
                {"id": "switch-3", "type": "switch", "label": "Switch 3"},
                {"id": "router-1", "type": "router", "label": "Router 1"},
                {"id": "host-2", "type": "host", "label": "Host 2"},
            ],
            "edges": [
                {"source": "host-1", "target": "switch-1", "weight": 1},
                {"source": "switch-1", "target": "switch-2", "weight": 2},
                {"source": "switch-2", "target": "host-2", "weight": 2},
                {"source": "switch-1", "target": "switch-3", "weight": 5},
                {"source": "switch-3", "target": "router-1", "weight": 3},
                {"source": "router-1", "target": "host-2", "weight": 2},
            ],
        }
        response = self.client.post("/api/topology", json=payload)
        self.assertEqual(response.status_code, 200)

    def test_topology_defaults_nodes_and_links_to_up_status(self):
        self._save_diamond_topology()

        topology = self.client.get("/api/topology").json
        self.assertTrue(all(node["status"] == "up" for node in topology["nodes"]))
        self.assertTrue(all(link["status"] == "up" for link in topology["links"]))

    def test_initial_metrics_report_simulated_defaults(self):
        response = self.client.get("/api/metrics")
        self.assertEqual(response.status_code, 200)
        data = response.json

        self.assertTrue(data["is_simulated"])
        self.assertEqual(data["metrics_source"], "graph_simulation")
        self.assertIsNone(data["active_route"])
        self.assertEqual(data["route_status"], "none")
        self.assertIsNone(data["total_cost"])
        self.assertIsNone(data["hops"])
        self.assertEqual(data["reroute_count"], 0)
        self.assertEqual(data["event_history"], [])

    def test_fail_link_on_active_route_reroutes_and_records_events(self):
        self._save_diamond_topology()

        route_response = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.assertEqual(route_response.status_code, 200)
        self.assertEqual(
            route_response.json["path"],
            ["host-1", "switch-1", "switch-2", "host-2"],
        )

        # Fail the link using reversed endpoint order to confirm undirected lookup
        fail_response = self.client.post(
            "/api/simulation/fail-link",
            json={"source": "switch-2", "target": "switch-1"},
        )
        self.assertEqual(fail_response.status_code, 200)
        self.assertTrue(fail_response.json["rerouted"])
        self.assertFalse(fail_response.json["route_lost"])
        self.assertEqual(fail_response.json["link"]["status"], "down")
        self.assertEqual(fail_response.json["reroute_count"], 1)
        self.assertEqual(
            fail_response.json["active_route"]["path"],
            ["host-1", "switch-1", "switch-3", "router-1", "host-2"],
        )
        self.assertEqual(fail_response.json["active_route"]["total_cost"], 11)
        self.assertEqual(fail_response.json["active_route"]["hops"], 4)

        # Verify metrics reflect the rerouted path and event history
        metrics = self.client.get("/api/metrics").json
        self.assertTrue(metrics["is_simulated"])
        self.assertEqual(metrics["route_status"], "active")
        self.assertEqual(
            metrics["active_route"],
            ["host-1", "switch-1", "switch-3", "router-1", "host-2"],
        )
        self.assertEqual(metrics["total_cost"], 11)
        self.assertEqual(metrics["hops"], 4)
        self.assertEqual(metrics["reroute_count"], 1)
        self.assertEqual(metrics["topology_summary"]["failed_link_count"], 1)
        event_types = [event["type"] for event in metrics["event_history"]]
        self.assertEqual(event_types, ["link_failed", "route_rerouted"])

        # Alternative routes should exclude the failed link
        alternatives = self.client.post(
            "/api/routes",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.assertEqual(alternatives.status_code, 200)
        self.assertEqual(len(alternatives.json["routes"]), 1)

    def test_fail_unused_link_does_not_reroute_or_increment_counter(self):
        self._save_diamond_topology()
        self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )

        fail_response = self.client.post(
            "/api/simulation/fail-link",
            json={"source": "switch-3", "target": "router-1"},
        )
        self.assertEqual(fail_response.status_code, 200)
        self.assertFalse(fail_response.json["rerouted"])
        self.assertFalse(fail_response.json["route_lost"])
        self.assertEqual(fail_response.json["reroute_count"], 0)

        metrics = self.client.get("/api/metrics").json
        self.assertEqual(
            metrics["active_route"],
            ["host-1", "switch-1", "switch-2", "host-2"],
        )
        self.assertEqual(
            [event["type"] for event in metrics["event_history"]],
            ["link_failed"],
        )

    def test_restore_link_makes_shorter_path_available_again(self):
        self._save_diamond_topology()
        self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.client.post(
            "/api/simulation/fail-link",
            json={"source": "switch-1", "target": "switch-2"},
        )

        restore_response = self.client.post(
            "/api/simulation/restore-link",
            json={"source": "switch-1", "target": "switch-2"},
        )
        self.assertEqual(restore_response.status_code, 200)
        self.assertEqual(restore_response.json["link"]["status"], "up")

        # Duplicate restore should be idempotent
        repeat_restore = self.client.post(
            "/api/simulation/restore-link",
            json={"source": "switch-1", "target": "switch-2"},
        )
        self.assertEqual(repeat_restore.status_code, 200)
        self.assertIn("already up", repeat_restore.json["message"])

        route_response = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.assertEqual(route_response.status_code, 200)
        self.assertEqual(
            route_response.json["path"],
            ["host-1", "switch-1", "switch-2", "host-2"],
        )

        metrics = self.client.get("/api/metrics").json
        self.assertEqual(metrics["topology_summary"]["failed_link_count"], 0)
        self.assertEqual(
            [event["type"] for event in metrics["event_history"]],
            ["link_failed", "route_rerouted", "link_restored"],
        )

    def test_fail_and_restore_switch_updates_routing_and_metrics(self):
        self._save_diamond_topology()
        self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )

        fail_response = self.client.post(
            "/api/simulation/fail-switch",
            json={"switch_id": "switch-2"},
        )
        self.assertEqual(fail_response.status_code, 200)
        self.assertTrue(fail_response.json["rerouted"])
        self.assertEqual(fail_response.json["switch"]["status"], "down")
        self.assertEqual(
            fail_response.json["active_route"]["path"],
            ["host-1", "switch-1", "switch-3", "router-1", "host-2"],
        )

        # Routing directly to the failed switch should report it is down
        down_endpoint = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "switch-2"},
        )
        self.assertEqual(down_endpoint.status_code, 404)
        self.assertIn("down", down_endpoint.json["error"])

        # Restore switch-2
        restore_response = self.client.post(
            "/api/simulation/restore-switch",
            json={"switch_id": "switch-2"},
        )
        self.assertEqual(restore_response.status_code, 200)
        self.assertEqual(restore_response.json["switch"]["status"], "up")

        metrics = self.client.get("/api/metrics").json
        self.assertEqual(metrics["topology_summary"]["failed_switch_count"], 0)
        self.assertEqual(
            [event["type"] for event in metrics["event_history"]],
            ["switch_failed", "route_rerouted", "switch_restored"],
        )

        route_response = self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.assertEqual(route_response.status_code, 200)
        self.assertEqual(
            route_response.json["path"],
            ["host-1", "switch-1", "switch-2", "host-2"],
        )

    def test_route_lost_when_no_alternative_path_exists(self):
        self._save_diamond_topology()
        self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )

        fail_response = self.client.post(
            "/api/simulation/fail-switch",
            json={"switch_id": "switch-1"},
        )
        self.assertEqual(fail_response.status_code, 200)
        self.assertFalse(fail_response.json["rerouted"])
        self.assertTrue(fail_response.json["route_lost"])
        self.assertEqual(fail_response.json["active_route"]["status"], "unreachable")
        self.assertIsNone(fail_response.json["active_route"]["path"])

        metrics = self.client.get("/api/metrics").json
        self.assertEqual(metrics["route_status"], "unreachable")
        self.assertIsNone(metrics["active_route"])
        self.assertIsNone(metrics["total_cost"])
        self.assertIsNone(metrics["hops"])
        self.assertEqual(
            [event["type"] for event in metrics["event_history"]],
            ["switch_failed", "route_lost"],
        )

    def test_simulation_and_routing_validation_errors(self):
        self._save_diamond_topology()

        # Missing / invalid link payloads
        self.assertEqual(
            self.client.post("/api/simulation/fail-link").status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/fail-link",
                json={"source": "host-1", "target": "host-1"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/fail-link",
                json={"source": "host-1", "target": "host-2"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/restore-link",
                json={"source": "host-1", "target": "missing"},
            ).status_code,
            404,
        )

        # Missing / invalid switch payloads
        self.assertEqual(
            self.client.post("/api/simulation/fail-switch").status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/fail-switch",
                json={"switch_id": "missing-switch"},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/fail-switch",
                json={"switch_id": "host-1"},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/simulation/restore-switch",
                json={"switch_id": "router-1"},
            ).status_code,
            400,
        )

        # Malformed/missing JSON on routing endpoints
        self.assertEqual(self.client.post("/api/route").status_code, 400)
        self.assertEqual(
            self.client.post(
                "/api/route",
                data="{",
                content_type="application/json",
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/api/routes",
                json={"source": "", "destination": "host-2"},
            ).status_code,
            400,
        )

    def test_clear_topology_resets_metrics_and_event_history(self):
        self._save_diamond_topology()
        self.client.post(
            "/api/route",
            json={"source": "host-1", "destination": "host-2"},
        )
        self.client.post(
            "/api/simulation/fail-link",
            json={"source": "switch-1", "target": "switch-2"},
        )

        self.client.delete("/api/topology")
        metrics = self.client.get("/api/metrics").json
        self.assertIsNone(metrics["active_route"])
        self.assertEqual(metrics["route_status"], "none")
        self.assertEqual(metrics["reroute_count"], 0)
        self.assertEqual(metrics["event_history"], [])
        self.assertEqual(metrics["topology_summary"]["total_nodes"], 0)


if __name__ == "__main__":
    unittest.main()
