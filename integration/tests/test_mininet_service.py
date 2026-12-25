import json
import threading
from types import SimpleNamespace
import unittest
import urllib.error
import urllib.request
from unittest.mock import MagicMock

from integration.dynamic_topology_builder import build_mininet_spec
from integration.mininet_service import (
    TOKEN_HEADER,
    MininetBridgeManager,
    create_bridge_server,
    introspect_network,
    parse_iperf3_json,
    parse_ovs_dump_flows,
    parse_ping_metrics,
)


def sample_topology():
    return {
        "nodes": [
            {"id": "host-1", "type": "host", "label": "Host 1"},
            {"id": "host-2", "type": "host", "label": "Host 2"},
            {"id": "switch-1", "type": "switch", "label": "Switch 1"},
        ],
        "links": [
            {"source": "host-1", "target": "switch-1", "weight": 1},
            {"source": "switch-1", "target": "host-2", "weight": 1},
        ],
    }


def multi_switch_topology():
    return {
        "nodes": [
            {"id": "host-1", "type": "host", "label": "Host 1"},
            {"id": "host-2", "type": "host", "label": "Host 2"},
            {"id": "host-3", "type": "host", "label": "Host 3"},
            {"id": "switch-1", "type": "switch", "label": "Switch 1"},
            {"id": "switch-2", "type": "switch", "label": "Switch 2"},
        ],
        "links": [
            {"source": "host-1", "target": "switch-1", "weight": 1},
            {"source": "switch-1", "target": "switch-2", "weight": 4},
            {"source": "switch-2", "target": "host-2", "weight": 2},
            {"source": "switch-2", "target": "host-3", "weight": 3},
        ],
    }


def build_fake_net(hosts_info, link_pairs):
    """Build a realistic mock Mininet object with hosts, links, and interfaces."""
    nodes = {}
    mn_hosts = []
    for name, ip, mac in hosts_info:
        host_obj = SimpleNamespace(
            name=name,
            IP=lambda _ip=ip: _ip,
            MAC=lambda _mac=mac: _mac,
        )
        nodes[name] = host_obj
        mn_hosts.append(host_obj)

    mn_links = []
    for n1, intf1_name, n2, intf2_name in link_pairs:
        node1 = nodes.setdefault(n1, SimpleNamespace(name=n1))
        node2 = nodes.setdefault(n2, SimpleNamespace(name=n2))
        mn_links.append(
            SimpleNamespace(
                intf1=SimpleNamespace(name=intf1_name, node=node1),
                intf2=SimpleNamespace(name=intf2_name, node=node2),
            )
        )

    net = MagicMock()
    net.hosts = mn_hosts
    net.links = mn_links
    net.get = MagicMock(side_effect=lambda name: nodes.get(name))
    net.pingAll.return_value = 0.0
    net.stop = MagicMock()
    return net


def make_request(url, method="GET", payload=None, token=None):
    headers = {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token is not None:
        headers[TOKEN_HEADER] = token
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class MininetBridgeServiceTests(unittest.TestCase):
    def setUp(self):
        self.fake_net = build_fake_net(
            hosts_info=[
                ("h1", "10.0.0.1", "00:00:00:00:00:01"),
                ("h2", "10.0.0.2", "00:00:00:00:00:02"),
            ],
            link_pairs=[
                ("h1", "h1-eth0", "s1", "s1-eth3"),
                ("s1", "s1-eth7", "h2", "h2-eth0"),
            ],
        )
        self.ofport_map = {"s1-eth3": 3, "s1-eth7": 7}
        self.controller_up = True

        self.manager = MininetBridgeManager(
            network_factory=lambda _spec: self.fake_net,
            controller_checker=lambda _ip, _port: self.controller_up,
            switch_waiter=lambda switches, timeout=15: [s["mn_name"] for s in switches],
            topology_inspector=lambda net, spec: introspect_network(
                net, spec, ofport_map=self.ofport_map
            ),
            flow_collector=lambda switches: [
                {
                    "id": sw["id"],
                    "mn_name": sw["mn_name"],
                    "dpid": sw["dpid"],
                    "explicit_route_packets": 4,
                    "explicit_route_bytes": 392,
                    "flows": [],
                }
                for sw in switches
            ],
            ovs_controller_toggler=MagicMock(),
        )
        self.token = "test-secret-token-123"
        self.server = create_bridge_server(
            self.manager,
            token=self.token,
            host="127.0.0.1",
            port=0,
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_refuses_non_loopback_bind_and_empty_token(self):
        with self.assertRaises(ValueError):
            create_bridge_server(self.manager, token=self.token, host="0.0.0.0", port=0)
        with self.assertRaises(ValueError):
            create_bridge_server(self.manager, token="", host="127.0.0.1", port=0)

    def test_rejects_unauthenticated_and_wrong_token_requests(self):
        for path, method in (
            ("/status", "GET"),
            ("/start", "POST"),
            ("/stop", "POST"),
            ("/verify", "POST"),
        ):
            with self.subTest(path=path):
                code, body = make_request(self.base_url + path, method=method)
                self.assertEqual(code, 401)
                self.assertIn("error", body)

                code2, _ = make_request(
                    self.base_url + path,
                    method=method,
                    token="wrong-token",
                )
                self.assertEqual(code2, 401)

    def test_full_lifecycle_start_verify_stop_and_single_instance(self):
        # Calling /stop when already idle must not deadlock
        code, idle_stop = make_request(
            f"{self.base_url}/stop",
            method="POST",
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(idle_stop["state"], "idle")

        code, status = make_request(f"{self.base_url}/status", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(status["state"], "idle")
        self.assertFalse(status["is_simulated"])
        self.assertEqual(status["metrics_source"], "mininet_live")
        self.assertEqual(status["inter_switch_links"], [])

        # Start live network and verify exact OVS port + host introspection
        code, started = make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(started["state"], "running")
        self.assertEqual(started["host_count"], 2)
        self.assertEqual(started["switch_count"], 1)
        self.assertEqual(started["connected_switches"], ["s1"])
        self.assertEqual(started["inter_switch_links"], [])

        hosts_by_id = {h["id"]: h for h in started["hosts"]}
        self.assertEqual(hosts_by_id["host-1"]["mac"], "00:00:00:00:00:01")
        self.assertEqual(hosts_by_id["host-1"]["ip"], "10.0.0.1")
        self.assertEqual(hosts_by_id["host-1"]["switch_dpid"], "0000000000000001")
        self.assertEqual(hosts_by_id["host-1"]["switch_port"], 3)
        self.assertEqual(hosts_by_id["host-2"]["switch_port"], 7)

        # /status returns the same introspected mappings
        code, status_running = make_request(f"{self.base_url}/status", token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(status_running["hosts"], started["hosts"])

        # Second concurrent start must be rejected with 409
        code, conflict = make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )
        self.assertEqual(code, 409)
        self.assertIn("already active", conflict["error"].lower())

        # Verify pingAll
        code, verify_data = make_request(
            f"{self.base_url}/verify",
            method="POST",
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertTrue(verify_data["passed"])
        self.assertEqual(verify_data["packet_loss_percent"], 0.0)
        self.assertFalse(verify_data["is_simulated"])
        self.assertEqual(verify_data["metrics_source"], "mininet_live")

        # Stop network cleanly (calls net.stop() only) and reset mappings
        code, stopped = make_request(
            f"{self.base_url}/stop",
            method="POST",
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(stopped["state"], "idle")
        self.assertEqual(stopped["hosts"], [])
        self.assertEqual(stopped["inter_switch_links"], [])
        self.fake_net.stop.assert_called_once()

    def test_multi_switch_introspection_records_non_sequential_ports(self):
        spec = build_mininet_spec(multi_switch_topology())
        net = build_fake_net(
            hosts_info=[
                ("h1", "10.0.0.1", "00:00:00:00:00:01"),
                ("h2", "10.0.0.2", "00:00:00:00:00:02"),
                ("h3", "10.0.0.3", "00:00:00:00:00:03"),
            ],
            link_pairs=[
                ("h1", "h1-eth0", "s1", "s1-eth5"),
                ("s1", "s1-eth9", "s2", "s2-eth2"),
                ("s2", "s2-eth4", "h2", "h2-eth0"),
                ("h3", "h3-eth0", "s2", "s2-eth8"),
            ],
        )
        ofport_map = {
            "s1-eth5": 5,
            "s1-eth9": 9,
            "s2-eth2": 2,
            "s2-eth4": 4,
            "s2-eth8": 8,
        }

        result = introspect_network(net, spec, ofport_map=ofport_map)
        hosts_by_id = {h["id"]: h for h in result["hosts"]}

        self.assertEqual(hosts_by_id["host-1"]["switch_id"], "switch-1")
        self.assertEqual(hosts_by_id["host-1"]["switch_dpid"], "0000000000000001")
        self.assertEqual(hosts_by_id["host-1"]["switch_port"], 5)

        self.assertEqual(hosts_by_id["host-2"]["switch_id"], "switch-2")
        self.assertEqual(hosts_by_id["host-2"]["switch_dpid"], "0000000000000002")
        self.assertEqual(hosts_by_id["host-2"]["switch_port"], 4)

        self.assertEqual(hosts_by_id["host-3"]["switch_id"], "switch-2")
        self.assertEqual(hosts_by_id["host-3"]["switch_port"], 8)

        self.assertEqual(len(result["inter_switch_links"]), 1)
        isl = result["inter_switch_links"][0]
        self.assertEqual(isl["source_id"], "switch-1")
        self.assertEqual(isl["target_id"], "switch-2")
        self.assertEqual(isl["source_dpid"], "0000000000000001")
        self.assertEqual(isl["target_dpid"], "0000000000000002")
        self.assertEqual(isl["source_port"], 9)
        self.assertEqual(isl["target_port"], 2)
        self.assertEqual(isl["weight"], 4.0)

    def test_introspection_rejects_missing_or_invalid_port_and_mac_mappings(self):
        spec = build_mininet_spec(multi_switch_topology())
        net = build_fake_net(
            hosts_info=[
                ("h1", "10.0.0.1", "00:00:00:00:00:01"),
                ("h2", "10.0.0.2", "00:00:00:00:00:02"),
                ("h3", "10.0.0.3", "00:00:00:00:00:03"),
            ],
            link_pairs=[
                ("h1", "h1-eth0", "s1", "s1-eth1"),
                ("s1", "s1-eth2", "s2", "s2-eth1"),
                ("s2", "s2-eth2", "h2", "h2-eth0"),
                ("s2", "s2-eth3", "h3", "h3-eth0"),
            ],
        )

        # Missing inter-switch ofport
        with self.assertRaises(ValueError):
            introspect_network(
                net,
                spec,
                ofport_map={"s1-eth1": 1, "s2-eth2": 2, "s2-eth3": 3},
            )

        # Non-positive ofport (-1 from failed OVS interface)
        with self.assertRaises(ValueError):
            introspect_network(
                net,
                spec,
                ofport_map={
                    "s1-eth1": -1,
                    "s1-eth2": 2,
                    "s2-eth1": 1,
                    "s2-eth2": 2,
                    "s2-eth3": 3,
                },
            )

        # Missing host MAC address
        net_no_mac = build_fake_net(
            hosts_info=[("h1", "10.0.0.1", None)],
            link_pairs=[("h1", "h1-eth0", "s1", "s1-eth1")],
        )
        small_spec = build_mininet_spec({
            "nodes": [
                {"id": "host-1", "type": "host", "label": "Host 1"},
                {"id": "switch-1", "type": "switch", "label": "Switch 1"},
            ],
            "links": [{"source": "host-1", "target": "switch-1", "weight": 1}],
        })
        with self.assertRaises(ValueError):
            introspect_network(net_no_mac, small_spec, ofport_map={"s1-eth1": 1})

    def test_start_cleans_up_mininet_if_introspection_fails(self):
        # Missing s1-eth7 in ofport_map causes introspection to fail
        self.ofport_map = {"s1-eth3": 3}
        code, body = make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )
        self.assertEqual(code, 500)
        self.assertIn("ofport", body["error"].lower())
        self.fake_net.stop.assert_called_once()

    def test_start_rejects_router_nodes_and_unreachable_controller(self):
        router_topo = {
            "nodes": [
                {"id": "host-1", "type": "host", "label": "Host 1"},
                {"id": "router-1", "type": "router", "label": "Router 1"},
            ],
            "links": [{"source": "host-1", "target": "router-1", "weight": 1}],
        }
        code, err = make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=router_topo,
            token=self.token,
        )
        self.assertEqual(code, 400)
        self.assertIn("router", err["error"].lower())

        self.controller_up = False
        code, err2 = make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )
        self.assertEqual(code, 503)
        self.assertIn("controller", err2["error"].lower())

    def test_ping_pair_parses_rtt_and_collects_flow_counters(self):
        # Mock h1.cmd output
        h1_node = self.fake_net.get("h1")
        h1_node.cmd = MagicMock(
            return_value=(
                "PING 10.0.0.2 (10.0.0.2) 56(84) bytes of data.\n"
                "--- 10.0.0.2 ping statistics ---\n"
                "4 packets transmitted, 4 received, 0% packet loss, time 3004ms\n"
                "rtt min/avg/max/mdev = 0.045/0.112/0.240/0.078 ms\n"
            )
        )

        # Must fail with 409 when idle
        code, err = make_request(
            f"{self.base_url}/ping-pair",
            method="POST",
            payload={"source_id": "host-1", "destination_id": "host-2", "count": 4},
            token=self.token,
        )
        self.assertEqual(code, 409)

        make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )

        code, res = make_request(
            f"{self.base_url}/ping-pair",
            method="POST",
            payload={"source_id": "host-1", "destination_id": "host-2", "count": 4},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["passed"])
        self.assertFalse(res["is_simulated"])
        self.assertEqual(res["packet_loss_percent"], 0.0)
        self.assertEqual(res["rtt_avg_ms"], 0.112)
        self.assertEqual(res["switch_flow_counters"][0]["explicit_route_packets"], 4)

        # Invalid host returns 400
        code_bad, _ = make_request(
            f"{self.base_url}/ping-pair",
            method="POST",
            payload={"source_id": "host-1", "destination_id": "missing-host"},
            token=self.token,
        )
        self.assertEqual(code_bad, 400)

    def test_parse_ping_and_ovs_dump_flows_helpers(self):
        parsed = parse_ping_metrics(
            "4 packets transmitted, 4 received, 0% packet loss\n"
            "rtt min/avg/max/mdev = 0.100/0.250/0.500/0.120 ms\n"
        )
        self.assertEqual(parsed["packet_loss_percent"], 0.0)
        self.assertEqual(parsed["rtt_min_ms"], 0.1)
        self.assertEqual(parsed["rtt_avg_ms"], 0.25)
        self.assertEqual(parsed["rtt_max_ms"], 0.5)

        flows = parse_ovs_dump_flows(
            " cookie=0x0, duration=5.0s, table=0, n_packets=5, n_bytes=490, "
            "priority=10,ip,nw_src=10.0.0.1,nw_dst=10.0.0.2 actions=output:2\n"
            " cookie=0x0, duration=5.0s, table=0, n_packets=1, n_bytes=42, "
            "priority=0 actions=CONTROLLER:65535\n"
        )
        self.assertEqual(len(flows), 2)
        self.assertEqual(flows[0]["priority"], 10)
        self.assertEqual(flows[0]["n_packets"], 5)
        self.assertEqual(flows[0]["n_bytes"], 490)
        self.assertEqual(flows[0]["actions"], "output:2")

    def test_fail_and_restore_link_and_switch_endpoints(self):
        # Must fail with 409 when idle
        code, _ = make_request(
            f"{self.base_url}/fail-link",
            method="POST",
            payload={"source": "host-1", "target": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code, 409)

        make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )

        # Fail link
        code, fl = make_request(
            f"{self.base_url}/fail-link",
            method="POST",
            payload={"source": "host-1", "target": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertTrue(fl["changed"])
        self.assertEqual(fl["link"]["status"], "down")
        self.fake_net.configLinkStatus.assert_called_with("h1", "s1", "down")

        # Idempotent repeat fail
        code, fl_dup = make_request(
            f"{self.base_url}/fail-link",
            method="POST",
            payload={"source": "switch-1", "target": "host-1"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertFalse(fl_dup["changed"])

        # Restore link
        code, rl = make_request(
            f"{self.base_url}/restore-link",
            method="POST",
            payload={"source": "host-1", "target": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(rl["link"]["status"], "up")

        # Fail non-existent link -> 404
        code_404, _ = make_request(
            f"{self.base_url}/fail-link",
            method="POST",
            payload={"source": "host-1", "target": "host-2"},
            token=self.token,
        )
        self.assertEqual(code_404, 404)

        # Fail switch -> disconnects controller & links
        code, fs = make_request(
            f"{self.base_url}/fail-switch",
            method="POST",
            payload={"switch_id": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(fs["switch"]["status"], "down")

        # Cannot restore link while its switch is down -> 409
        code_conflict, _ = make_request(
            f"{self.base_url}/restore-link",
            method="POST",
            payload={"source": "host-1", "target": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code_conflict, 409)

        # Restore switch
        code, rs = make_request(
            f"{self.base_url}/restore-switch",
            method="POST",
            payload={"switch_id": "switch-1"},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(rs["switch"]["status"], "up")

    def test_parse_iperf3_json_and_telemetry_and_iperf_endpoints(self):
        raw_ok = json.dumps({
            "end": {
                "sum_sent": {"bytes": 125000000, "seconds": 3.0, "bits_per_second": 333333333.3, "retransmits": 0},
                "sum_received": {"bytes": 124900000, "seconds": 3.001, "bits_per_second": 332900000.0},
            }
        })
        parsed = parse_iperf3_json(raw_ok)
        self.assertEqual(parsed["throughput_mbps"], 332.9)
        self.assertEqual(parsed["measurement_method"], "iperf3_tcp")
        self.assertEqual(parsed["retransmits"], 0)

        with self.assertRaises(ValueError):
            parse_iperf3_json(json.dumps({"error": "unable to connect"}))

        # Telemetry when idle reports counters_available=False honestly
        code, idle_tel = make_request(f"{self.base_url}/telemetry", token=self.token)
        self.assertEqual(code, 200)
        self.assertFalse(idle_tel["running"])
        self.assertFalse(idle_tel["counters_available"])

        # Start and check live telemetry + /iperf-pair
        make_request(
            f"{self.base_url}/start",
            method="POST",
            payload=sample_topology(),
            token=self.token,
        )
        code, live_tel = make_request(f"{self.base_url}/telemetry", token=self.token)
        self.assertEqual(code, 200)
        self.assertTrue(live_tel["running"])
        self.assertTrue(live_tel["counters_available"])
        self.assertEqual(live_tel["total_explicit_packets"], 4)

        h1_node = self.fake_net.get("h1")
        h2_node = self.fake_net.get("h2")
        fake_proc = MagicMock()
        h2_node.popen = MagicMock(return_value=fake_proc)
        h1_node.cmd = MagicMock(return_value=raw_ok)

        code, tp = make_request(
            f"{self.base_url}/iperf-pair",
            method="POST",
            payload={"source_id": "host-1", "destination_id": "host-2", "duration": 3},
            token=self.token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(tp["throughput_mbps"], 332.9)
        self.assertFalse(tp["is_simulated"])
        fake_proc.terminate.assert_called_once()

        # Invalid duration returns 400
        code_bad, _ = make_request(
            f"{self.base_url}/iperf-pair",
            method="POST",
            payload={"source_id": "host-1", "destination_id": "host-2", "duration": 99},
            token=self.token,
        )
        self.assertEqual(code_bad, 400)


if __name__ == "__main__":
    unittest.main()
