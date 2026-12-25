import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock
import urllib.error
import urllib.request

from os_ken.controller.handler import DEAD_DISPATCHER, MAIN_DISPATCHER
from os_ken.lib.packet import ether_types, ethernet, packet
from os_ken.ofproto import ofproto_v1_3, ofproto_v1_3_parser

from controller.sdn_controller import SDNLearningSwitchController, TOKEN_HEADER


def build_eth_frame(src, dst, ethertype=ether_types.ETH_TYPE_IP):
    pkt = packet.Packet()
    pkt.add_protocol(ethernet.ethernet(src=src, dst=dst, ethertype=ethertype))
    pkt.serialize()
    return bytes(pkt.data)


def build_fake_datapath(dpid=1):
    datapath = MagicMock()
    datapath.id = dpid
    datapath.ofproto = ofproto_v1_3
    datapath.ofproto_parser = ofproto_v1_3_parser
    datapath.send_msg = MagicMock()
    datapath.set_xid = MagicMock(side_effect=lambda req: setattr(req, "xid", 99))
    return datapath


def make_api_request(url, method="GET", payload=None, token=None):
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


class SDNLearningSwitchControllerTests(unittest.TestCase):
    def setUp(self):
        self.controller = SDNLearningSwitchController(start_http_server=False)
        self.datapath = build_fake_datapath(dpid=1)

    def test_controller_initializes_with_openflow_13(self):
        self.assertEqual(self.controller.OFP_VERSIONS, [ofproto_v1_3.OFP_VERSION])
        self.assertEqual(self.controller.datapaths, {})
        self.assertEqual(self.controller.mac_to_port, {})

    def test_switch_features_registers_switch_and_installs_table_miss_flow(self):
        ev = SimpleNamespace(msg=SimpleNamespace(datapath=self.datapath))
        self.controller.switch_features_handler(ev)

        self.assertIn(1, self.controller.datapaths)
        self.assertEqual(self.controller.mac_to_port[1], {})
        self.datapath.send_msg.assert_called_once()

        sent_msg = self.datapath.send_msg.call_args.args[0]
        self.assertIsInstance(sent_msg, ofproto_v1_3_parser.OFPFlowMod)
        self.assertEqual(sent_msg.priority, 0)
        actions = sent_msg.instructions[0].actions
        self.assertEqual(actions[0].port, ofproto_v1_3.OFPP_CONTROLLER)
        self.assertEqual(actions[0].max_len, ofproto_v1_3.OFPCML_NO_BUFFER)

    def test_state_change_tracks_register_and_disconnect_cleanup(self):
        ev_up = SimpleNamespace(datapath=self.datapath, state=MAIN_DISPATCHER)
        self.controller.state_change_handler(ev_up)
        self.assertIn(1, self.controller.datapaths)
        self.controller.mac_to_port[1]["00:00:00:00:00:01"] = 1

        ev_down = SimpleNamespace(datapath=self.datapath, state=DEAD_DISPATCHER)
        self.controller.state_change_handler(ev_down)
        self.assertNotIn(1, self.controller.datapaths)
        self.assertNotIn(1, self.controller.mac_to_port)

    def test_packet_in_unknown_destination_learns_mac_and_floods(self):
        raw_frame = build_eth_frame("00:00:00:00:00:01", "00:00:00:00:00:02")
        msg = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 1},
            buffer_id=ofproto_v1_3.OFP_NO_BUFFER,
            data=raw_frame,
        )
        self.controller.packet_in_handler(SimpleNamespace(msg=msg))

        self.assertEqual(self.controller.mac_to_port[1]["00:00:00:00:00:01"], 1)
        self.datapath.send_msg.assert_called_once()

        sent_msg = self.datapath.send_msg.call_args.args[0]
        self.assertIsInstance(sent_msg, ofproto_v1_3_parser.OFPPacketOut)
        self.assertEqual(sent_msg.actions[0].port, ofproto_v1_3.OFPP_FLOOD)
        self.assertEqual(sent_msg.data, raw_frame)

    def test_packet_in_known_destination_installs_flow_and_forwards(self):
        self.controller.mac_to_port[1] = {"00:00:00:00:00:01": 1}
        raw_frame = build_eth_frame("00:00:00:00:00:02", "00:00:00:00:00:01")
        msg = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 2},
            buffer_id=ofproto_v1_3.OFP_NO_BUFFER,
            data=raw_frame,
        )
        self.controller.packet_in_handler(SimpleNamespace(msg=msg))

        self.assertEqual(self.controller.mac_to_port[1]["00:00:00:00:00:02"], 2)
        self.assertEqual(self.datapath.send_msg.call_count, 2)

        flow_mod = self.datapath.send_msg.call_args_list[0].args[0]
        packet_out = self.datapath.send_msg.call_args_list[1].args[0]
        self.assertIsInstance(flow_mod, ofproto_v1_3_parser.OFPFlowMod)
        self.assertEqual(flow_mod.priority, 1)

        self.assertIsInstance(packet_out, ofproto_v1_3_parser.OFPPacketOut)
        self.assertEqual(packet_out.actions[0].port, 1)

    def test_packet_in_known_buffered_destination_skips_packet_out(self):
        self.controller.mac_to_port[1] = {"00:00:00:00:00:01": 1}
        raw_frame = build_eth_frame("00:00:00:00:00:02", "00:00:00:00:00:01")
        msg = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 2},
            buffer_id=42,
            data=raw_frame,
        )
        self.controller.packet_in_handler(SimpleNamespace(msg=msg))

        self.datapath.send_msg.assert_called_once()
        flow_mod = self.datapath.send_msg.call_args.args[0]
        self.assertEqual(flow_mod.buffer_id, 42)

    def test_packet_in_ignores_lldp_frames(self):
        raw_frame = build_eth_frame(
            "00:00:00:00:00:01",
            "01:80:c2:00:00:0e",
            ethertype=ether_types.ETH_TYPE_LLDP,
        )
        msg = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 1},
            buffer_id=ofproto_v1_3.OFP_NO_BUFFER,
            data=raw_frame,
        )
        self.controller.packet_in_handler(SimpleNamespace(msg=msg))

        self.assertEqual(self.controller.mac_to_port, {})
        self.datapath.send_msg.assert_not_called()

    def test_install_route_bidirectional_ipv4_and_arp_and_replace_and_replay(self):
        dp1 = build_fake_datapath(dpid=1)
        dp2 = build_fake_datapath(dpid=2)
        dp3 = build_fake_datapath(dpid=3)
        for dp in (dp1, dp2, dp3):
            self.controller.switch_features_handler(
                SimpleNamespace(msg=SimpleNamespace(datapath=dp))
            )
            dp.send_msg.reset_mock()

        # Install path across switches 1 -> 2
        res1 = self.controller.install_route({
            "src_ip": "10.0.0.1",
            "dst_ip": "10.0.0.2",
            "hops": [
                {"dpid": "0000000000000001", "forward_port": 3, "reverse_port": 1},
                {"dpid": "0000000000000002", "forward_port": 4, "reverse_port": 2},
            ],
        })
        self.assertEqual(res1["status"], "installed")
        self.assertFalse(res1["replaced"])
        self.assertEqual(res1["switches_configured"], 2)

        # 4 flow mods per switch: IPv4 fwd, IPv4 rev, ARP fwd, ARP rev
        self.assertEqual(dp1.send_msg.call_count, 4)
        self.assertEqual(dp2.send_msg.call_count, 4)
        for call in dp1.send_msg.call_args_list:
            mod = call.args[0]
            self.assertEqual(mod.priority, self.controller.EXPLICIT_ROUTE_PRIORITY)

        # Replace route with switches 1 -> 3
        dp1.send_msg.reset_mock()
        dp2.send_msg.reset_mock()
        res2 = self.controller.install_route({
            "src_ip": "10.0.0.1",
            "dst_ip": "10.0.0.2",
            "hops": [
                {"dpid": "0000000000000001", "forward_port": 5, "reverse_port": 1},
                {"dpid": "0000000000000003", "forward_port": 6, "reverse_port": 2},
            ],
        })
        self.assertTrue(res2["replaced"])
        # dp2 received 4 OFPFC_DELETE messages
        self.assertEqual(dp2.send_msg.call_count, 4)
        self.assertTrue(
            all(c.args[0].command == ofproto_v1_3.OFPFC_DELETE for c in dp2.send_msg.call_args_list)
        )
        # dp3 received 4 new flow mods
        self.assertEqual(dp3.send_msg.call_count, 4)

        # Reconnect dp3 -> table-miss (1) + 4 replayed route flows = 5
        dp3.send_msg.reset_mock()
        self.controller.switch_features_handler(
            SimpleNamespace(msg=SimpleNamespace(datapath=dp3))
        )
        self.assertEqual(dp3.send_msg.call_count, 5)

        # Clear routes
        dp1.send_msg.reset_mock()
        dp3.send_msg.reset_mock()
        cleared = self.controller.clear_routes()
        self.assertEqual(cleared["cleared_routes"], ["10.0.0.1->10.0.0.2"])
        self.assertEqual(dp1.send_msg.call_count, 4)
        self.assertEqual(dp3.send_msg.call_count, 4)

    def test_http_control_api_auth_and_endpoints(self):
        dp1 = build_fake_datapath(dpid=1)
        self.controller.switch_features_handler(
            SimpleNamespace(msg=SimpleNamespace(datapath=dp1))
        )

        token = "controller-secret-123"
        with self.assertRaises(ValueError):
            self.controller.create_control_server(token=token, host="0.0.0.0", port=0)

        server = self.controller.create_control_server(token=token, host="127.0.0.1", port=0)
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            # Unauthorized request rejected
            code, _ = make_api_request(f"{base_url}/status")
            self.assertEqual(code, 401)

            # Status OK with token
            code, status = make_api_request(f"{base_url}/status", token=token)
            self.assertEqual(code, 200)
            self.assertEqual(status["connected_switches"], ["0000000000000001"])

            # Install route for missing switch returns 409
            code, err = make_api_request(
                f"{base_url}/routes/install",
                method="POST",
                payload={
                    "src_ip": "10.0.0.1",
                    "dst_ip": "10.0.0.2",
                    "hops": [
                        {"dpid": "0000000000000099", "forward_port": 2, "reverse_port": 1}
                    ],
                },
                token=token,
            )
            self.assertEqual(code, 409)
            self.assertIn("not connected", err["error"].lower())

            # Install valid route on connected switch
            code, installed = make_api_request(
                f"{base_url}/routes/install",
                method="POST",
                payload={
                    "src_ip": "10.0.0.1",
                    "dst_ip": "10.0.0.2",
                    "hops": [
                        {"dpid": "0000000000000001", "forward_port": 2, "reverse_port": 1}
                    ],
                },
                token=token,
            )
            self.assertEqual(code, 200)
            self.assertEqual(installed["status"], "installed")

            # Clear routes
            code, cleared = make_api_request(
                f"{base_url}/routes/clear",
                method="POST",
                payload={},
                token=token,
            )
            self.assertEqual(code, 200)
            self.assertEqual(cleared["cleared_routes"], ["10.0.0.1->10.0.0.2"])

            # Verify events endpoint records switch connection
            code, events_body = make_api_request(f"{base_url}/events", token=token)
            self.assertEqual(code, 200)
            self.assertTrue(
                any(ev["type"] == "switch_connected" for ev in events_body["events"])
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_port_status_handler_records_link_down_event(self):
        dp = build_fake_datapath(dpid=1)
        desc = SimpleNamespace(
            port_no=2,
            name=b"s1-eth2",
            state=ofproto_v1_3.OFPPS_LINK_DOWN,
            config=0,
        )
        ev = SimpleNamespace(
            msg=SimpleNamespace(
                datapath=dp,
                reason=ofproto_v1_3.OFPPR_MODIFY,
                desc=desc,
            )
        )
        self.controller.port_status_handler(ev)

        self.assertEqual(len(self.controller.openflow_events), 1)
        recorded = self.controller.openflow_events[0]
        self.assertEqual(recorded["type"], "port_status")
        self.assertEqual(recorded["details"]["port_no"], 2)
        self.assertEqual(recorded["details"]["name"], "s1-eth2")
        self.assertTrue(recorded["details"]["link_down"])

    def test_broadcast_flood_deduplication_prevents_loop_storms(self):
        raw_frame = build_eth_frame(
            "00:00:00:00:00:01",
            "ff:ff:ff:ff:ff:ff",
            ethertype=ether_types.ETH_TYPE_ARP,
        )
        msg1 = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 1},
            buffer_id=ofproto_v1_3.OFP_NO_BUFFER,
            data=raw_frame,
        )
        msg2 = SimpleNamespace(
            datapath=self.datapath,
            match={"in_port": 2},
            buffer_id=ofproto_v1_3.OFP_NO_BUFFER,
            data=raw_frame,
        )
        self.controller.packet_in_handler(SimpleNamespace(msg=msg1))
        self.controller.packet_in_handler(SimpleNamespace(msg=msg2))

        # Second identical flood within 1s is suppressed
        self.datapath.send_msg.assert_called_once()


if __name__ == "__main__":
    unittest.main()
