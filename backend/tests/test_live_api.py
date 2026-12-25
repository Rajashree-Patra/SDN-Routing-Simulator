import os
import unittest
from unittest.mock import patch

from backend.app import app
from backend.controllers.live_controller import reset_live_state
from backend.controllers.topology_controller import topology_manager


def diamond_topology():
    return {
        "nodes": [
            {"id": "host-1", "type": "host", "label": "Host 1"},
            {"id": "switch-1", "type": "switch", "label": "Switch 1"},
            {"id": "switch-2", "type": "switch", "label": "Switch 2"},
            {"id": "switch-3", "type": "switch", "label": "Switch 3"},
            {"id": "switch-4", "type": "switch", "label": "Switch 4"},
            {"id": "host-2", "type": "host", "label": "Host 2"},
        ],
        "edges": [
            {"source": "host-1", "target": "switch-1", "weight": 1},
            {"source": "switch-1", "target": "switch-2", "weight": 1},
            {"source": "switch-2", "target": "switch-4", "weight": 1},
            {"source": "switch-1", "target": "switch-3", "weight": 5},
            {"source": "switch-3", "target": "switch-4", "weight": 5},
            {"source": "switch-4", "target": "host-2", "weight": 1},
        ],
    }


def diamond_bridge_status():
    return {
        "available": True,
        "running": True,
        "state": "running",
        "hosts": [
            {
                "id": "host-1",
                "mn_name": "h1",
                "ip": "10.0.0.1",
                "mac": "00:00:00:00:00:01",
                "switch_id": "switch-1",
                "switch_dpid": "0000000000000001",
                "switch_port": 1,
            },
            {
                "id": "host-2",
                "mn_name": "h2",
                "ip": "10.0.0.2",
                "mac": "00:00:00:00:00:02",
                "switch_id": "switch-4",
                "switch_dpid": "0000000000000004",
                "switch_port": 3,
            },
        ],
        "switches": [
            {"id": "switch-1", "mn_name": "s1", "dpid": "0000000000000001"},
            {"id": "switch-2", "mn_name": "s2", "dpid": "0000000000000002"},
            {"id": "switch-3", "mn_name": "s3", "dpid": "0000000000000003"},
            {"id": "switch-4", "mn_name": "s4", "dpid": "0000000000000004"},
        ],
        "inter_switch_links": [
            {
                "source_id": "switch-1",
                "target_id": "switch-2",
                "source_port": 2,
                "target_port": 1,
            },
            {
                "source_id": "switch-2",
                "target_id": "switch-4",
                "source_port": 2,
                "target_port": 1,
            },
            {
                "source_id": "switch-1",
                "target_id": "switch-3",
                "source_port": 3,
                "target_port": 1,
            },
            {
                "source_id": "switch-3",
                "target_id": "switch-4",
                "source_port": 2,
                "target_port": 2,
            },
        ],
    }


class LiveApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        topology_manager.clear()
        reset_live_state()

    def tearDown(self):
        topology_manager.clear()
        reset_live_state()

    def _save_sample_topology(self):
        response = self.client.post(
            "/api/topology",
            json={
                "nodes": [
                    {"id": "host-1", "type": "host", "label": "Host 1"},
                    {"id": "switch-1", "type": "switch", "label": "Switch 1"},
                    {"id": "host-2", "type": "host", "label": "Host 2"},
                ],
                "edges": [
                    {"source": "host-1", "target": "switch-1", "weight": 1},
                    {"source": "switch-1", "target": "host-2", "weight": 1},
                ],
            },
        )
        self.assertEqual(response.status_code, 200)

    def test_status_when_bridge_offline_returns_graceful_state(self):
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(
                None,
                {
                    "available": False,
                    "is_simulated": False,
                    "metrics_source": "mininet_live",
                    "state": "bridge_offline",
                    "running": False,
                    "error": "Mininet bridge is not reachable.",
                },
            ),
        ):
            response = self.client.get("/api/live/status")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json["available"])
        self.assertEqual(response.json["state"], "bridge_offline")
        self.assertFalse(response.json["is_simulated"])

    def test_status_reports_auth_mismatch_as_bad_gateway(self):
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(401, {"error": "Unauthorized"}),
        ):
            response = self.client.get("/api/live/status")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json["state"], "unauthorized")

    def test_start_requires_saved_topology(self):
        response = self.client.post("/api/live/start")
        self.assertEqual(response.status_code, 400)
        self.assertIn("No saved topology", response.json["error"])

    def test_start_forwards_saved_topology_to_bridge(self):
        self._save_sample_topology()
        expected_status = {
            "available": True,
            "is_simulated": False,
            "metrics_source": "mininet_live",
            "state": "running",
            "running": True,
            "host_count": 2,
            "switch_count": 1,
        }

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, expected_status),
        ) as mock_bridge:
            response = self.client.post("/api/live/start")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["state"], "running")
        mock_bridge.assert_called_once()

    def test_stop_and_verify_forward_and_handle_offline_bridge(self):
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, {"state": "idle", "running": False}),
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(200, {"status": "cleared"}),
        ) as mock_ctrl:
            stop_res = self.client.post("/api/live/stop")
        self.assertEqual(stop_res.status_code, 200)
        mock_ctrl.assert_called_once()

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(
                200,
                {
                    "is_simulated": False,
                    "metrics_source": "mininet_live",
                    "packet_loss_percent": 0.0,
                    "passed": True,
                },
            ),
        ):
            verify_res = self.client.post("/api/live/verify")
        self.assertEqual(verify_res.status_code, 200)
        self.assertTrue(verify_res.json["passed"])

    def test_install_route_translates_diamond_dijkstra_and_alternative_paths(self):
        self.client.post("/api/topology", json=diamond_topology())

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, diamond_bridge_status()),
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(
                200,
                {"status": "installed", "route_key": "10.0.0.1->10.0.0.2", "replaced": False},
            ),
        ) as mock_ctrl:
            # Install shortest path (through switch-2)
            res = self.client.post(
                "/api/live/install-route",
                json={"source": "host-1", "destination": "host-2"},
            )

        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json["is_simulated"])
        self.assertEqual(
            res.json["path"],
            ["host-1", "switch-1", "switch-2", "switch-4", "host-2"],
        )
        self.assertEqual(res.json["total_cost"], 4)

        _, ctrl_kwargs = mock_ctrl.call_args
        hops = ctrl_kwargs["payload"]["hops"]
        self.assertEqual(
            hops,
            [
                {"dpid": "0000000000000001", "forward_port": 2, "reverse_port": 1},
                {"dpid": "0000000000000002", "forward_port": 2, "reverse_port": 1},
                {"dpid": "0000000000000004", "forward_port": 3, "reverse_port": 1},
            ],
        )

        # Install alternative path (through switch-3)
        alt_path = ["host-1", "switch-1", "switch-3", "switch-4", "host-2"]
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, diamond_bridge_status()),
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(
                200,
                {"status": "installed", "route_key": "10.0.0.1->10.0.0.2", "replaced": True},
            ),
        ) as mock_ctrl_alt:
            res_alt = self.client.post(
                "/api/live/install-route",
                json={"source": "host-1", "destination": "host-2", "path": alt_path},
            )

        self.assertEqual(res_alt.status_code, 200)
        self.assertTrue(res_alt.json["replaced"])
        alt_hops = mock_ctrl_alt.call_args.kwargs["payload"]["hops"]
        self.assertEqual(
            alt_hops,
            [
                {"dpid": "0000000000000001", "forward_port": 3, "reverse_port": 1},
                {"dpid": "0000000000000003", "forward_port": 2, "reverse_port": 1},
                {"dpid": "0000000000000004", "forward_port": 3, "reverse_port": 2},
            ],
        )

    def test_install_route_rejects_failed_link_and_invalid_paths(self):
        self.client.post("/api/topology", json=diamond_topology())
        self.client.post(
            "/api/simulation/fail-link",
            json={"source": "switch-1", "target": "switch-2"},
        )

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, diamond_bridge_status()),
        ):
            res = self.client.post(
                "/api/live/install-route",
                json={
                    "path": ["host-1", "switch-1", "switch-2", "switch-4", "host-2"],
                },
            )
        self.assertEqual(res.status_code, 400)
        self.assertIn("down", res.json["error"].lower())

        # Reject path not ending at a host
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, diamond_bridge_status()),
        ):
            res_bad = self.client.post(
                "/api/live/install-route",
                json={"path": ["host-1", "switch-1", "switch-4"]},
            )
        self.assertEqual(res_bad.status_code, 400)

    def test_ping_pair_validates_hosts_and_forwards(self):
        self._save_sample_topology()

        bad = self.client.post(
            "/api/live/ping-pair",
            json={"source": "host-1", "destination": "switch-1"},
        )
        self.assertEqual(bad.status_code, 400)

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(
                200,
                {
                    "is_simulated": False,
                    "metrics_source": "mininet_live",
                    "passed": True,
                    "packet_loss_percent": 0.0,
                    "rtt_avg_ms": 0.123,
                    "switch_flow_counters": [
                        {"id": "switch-1", "mn_name": "s1", "explicit_route_packets": 4}
                    ],
                },
            ),
        ):
            ok_res = self.client.post(
                "/api/live/ping-pair",
                json={"source": "host-1", "destination": "host-2", "count": 4},
            )
        self.assertEqual(ok_res.status_code, 200)
        self.assertTrue(ok_res.json["passed"])
        self.assertFalse(ok_res.json["is_simulated"])
        self.assertEqual(ok_res.json["rtt_avg_ms"], 0.123)

    def test_rejects_non_loopback_bridge_url(self):
        with patch.dict(
            os.environ,
            {"MININET_BRIDGE_URL": "http://192.168.1.50:5051"},
            clear=False,
        ):
            response = self.client.get("/api/live/status")

        self.assertEqual(response.status_code, 500)
        self.assertIn("loopback", response.json["error"].lower())

    def test_live_fail_link_triggers_automatic_reroute_and_route_lost(self):
        self.client.post("/api/topology", json=diamond_topology())

        # Install shortest path via switch-2
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, diamond_bridge_status()),
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(200, {"status": "installed", "route_key": "10.0.0.1->10.0.0.2", "replaced": False}),
        ):
            res = self.client.post(
                "/api/live/install-route",
                json={"source": "host-1", "destination": "host-2"},
            )
        self.assertEqual(res.status_code, 200)

        # Fail link switch-1 <-> switch-2 -> auto-reroutes via switch-3
        def fake_bridge(path, method="GET", payload=None, timeout=25):
            if path == "/fail-link":
                return (200, {"changed": True, "link": {"source": "switch-1", "target": "switch-2", "status": "down"}, "message": "down"})
            if path == "/status":
                return (200, diamond_bridge_status())
            return (200, {})

        with patch(
            "backend.controllers.live_controller._call_bridge",
            side_effect=fake_bridge,
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(200, {"status": "installed", "route_key": "10.0.0.1->10.0.0.2", "replaced": True}),
        ) as mock_ctrl:
            fail_res = self.client.post(
                "/api/live/fail-link",
                json={"source": "switch-1", "target": "switch-2"},
            )

        self.assertEqual(fail_res.status_code, 200)
        self.assertTrue(fail_res.json["rerouted"])
        self.assertFalse(fail_res.json["route_lost"])
        self.assertEqual(fail_res.json["reroute_count"], 1)
        self.assertEqual(
            fail_res.json["active_route"]["path"],
            ["host-1", "switch-1", "switch-3", "switch-4", "host-2"],
        )
        # Verify OS-Ken received replacement hops via switch-3
        hops = mock_ctrl.call_args.kwargs["payload"]["hops"]
        self.assertEqual(
            [h["dpid"] for h in hops],
            ["0000000000000001", "0000000000000003", "0000000000000004"],
        )

        # Fail switch-3 -> no alternative route remains -> route_lost
        def fake_bridge_sw(path, method="GET", payload=None, timeout=25):
            if path == "/fail-switch":
                return (200, {"changed": True, "switch": {"id": "switch-3", "status": "down"}, "message": "down"})
            return (200, {})

        with patch(
            "backend.controllers.live_controller._call_bridge",
            side_effect=fake_bridge_sw,
        ), patch(
            "backend.controllers.live_controller._call_controller",
            return_value=(200, {"status": "cleared"}),
        ):
            sw_res = self.client.post(
                "/api/live/fail-switch",
                json={"switch_id": "switch-3"},
            )

        self.assertEqual(sw_res.status_code, 200)
        self.assertFalse(sw_res.json["rerouted"])
        self.assertTrue(sw_res.json["route_lost"])

        # Metrics reflect live reroute count and event history
        metrics = self.client.get("/api/live/metrics").json
        self.assertFalse(metrics["is_simulated"])
        self.assertEqual(metrics["reroute_count"], 1)
        self.assertEqual(metrics["route_status"], "unreachable")
        event_types = [ev["type"] for ev in metrics["event_history"]]
        self.assertIn("live_route_rerouted", event_types)
        self.assertIn("live_route_lost", event_types)

    def test_live_fail_switch_validation_and_restore(self):
        self.client.post("/api/topology", json=diamond_topology())

        # Non-switch rejected with 400
        bad = self.client.post(
            "/api/live/fail-switch",
            json={"switch_id": "host-1"},
        )
        self.assertEqual(bad.status_code, 400)

        # Restore link & switch
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, {"changed": True, "link": {"source": "switch-1", "target": "switch-2", "status": "up"}, "message": "up"}),
        ):
            rl = self.client.post(
                "/api/live/restore-link",
                json={"source": "switch-1", "target": "switch-2"},
            )
        self.assertEqual(rl.status_code, 200)

        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(200, {"changed": True, "switch": {"id": "switch-2", "status": "up"}, "message": "up"}),
        ):
            rs = self.client.post(
                "/api/live/restore-switch",
                json={"switch_id": "switch-2"},
            )
        self.assertEqual(rs.status_code, 200)

    def test_analytics_session_throughput_telemetry_and_reset(self):
        self.client.post("/api/topology", json=diamond_topology())

        # Record a real-labeled ping sample
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(
                200,
                {
                    "timestamp": "2026-12-25T12:00:00+00:00",
                    "is_simulated": False,
                    "metrics_source": "mininet_live",
                    "passed": True,
                    "packet_loss_percent": 0.0,
                    "rtt_min_ms": 0.05,
                    "rtt_avg_ms": 0.12,
                    "rtt_max_ms": 0.25,
                },
            ),
        ):
            self.assertEqual(
                self.client.post(
                    "/api/live/ping-pair",
                    json={"source": "host-1", "destination": "host-2"},
                ).status_code,
                200,
            )

        # Reject invalid duration on throughput
        bad_tp = self.client.post(
            "/api/live/throughput",
            json={"source": "host-1", "destination": "host-2", "duration": 0},
        )
        self.assertEqual(bad_tp.status_code, 400)

        # Record throughput sample
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(
                200,
                {
                    "timestamp": "2026-12-25T12:00:05+00:00",
                    "is_simulated": False,
                    "metrics_source": "mininet_live",
                    "throughput_mbps": 450.5,
                    "bytes_sent": 100000,
                    "bytes_received": 100000,
                    "retransmits": 0,
                    "duration_seconds": 3.0,
                    "measurement_method": "iperf3_tcp",
                },
            ),
        ):
            tp_res = self.client.post(
                "/api/live/throughput",
                json={"source": "host-1", "destination": "host-2", "duration": 3},
            )
        self.assertEqual(tp_res.status_code, 200)

        # Telemetry offline returns counters_available=False honestly
        with patch(
            "backend.controllers.live_controller._call_bridge",
            return_value=(None, {"error": "bridge offline"}),
        ):
            tel_res = self.client.get("/api/live/telemetry")
        self.assertEqual(tel_res.status_code, 200)
        self.assertFalse(tel_res.json["counters_available"])

        # Analytics aggregates both samples with explicit methods
        analytics = self.client.get("/api/live/analytics").json
        self.assertFalse(analytics["is_simulated"])
        self.assertEqual(analytics["measurement_methods"]["latency"], "mininet_icmp_ping")
        self.assertEqual(analytics["measurement_methods"]["throughput"], "iperf3_tcp")
        self.assertEqual(analytics["summary"]["avg_latency_ms"], 0.12)
        self.assertEqual(analytics["summary"]["avg_throughput_mbps"], 450.5)
        self.assertEqual(len(analytics["comparisons"]), 2)

        # Reset session clears samples cleanly
        reset_res = self.client.post("/api/live/analytics/reset")
        self.assertEqual(reset_res.status_code, 200)
        after_reset = self.client.get("/api/live/analytics").json
        self.assertEqual(after_reset["latency_samples"], [])
        self.assertEqual(after_reset["throughput_samples"], [])
        self.assertEqual(after_reset["comparisons"], [])


if __name__ == "__main__":
    unittest.main()
