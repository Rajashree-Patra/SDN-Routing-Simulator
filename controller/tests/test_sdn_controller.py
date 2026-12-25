import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from os_ken.controller.handler import DEAD_DISPATCHER, MAIN_DISPATCHER
from os_ken.lib.packet import ether_types, ethernet, packet
from os_ken.ofproto import ofproto_v1_3, ofproto_v1_3_parser

from controller.sdn_controller import SDNLearningSwitchController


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
    return datapath


class SDNLearningSwitchControllerTests(unittest.TestCase):
    def setUp(self):
        self.controller = SDNLearningSwitchController()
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
        self.assertEqual(flow_mod.idle_timeout, self.controller.FLOW_IDLE_TIMEOUT)
        self.assertEqual(flow_mod.match["in_port"], 2)
        self.assertEqual(flow_mod.match["eth_src"], "00:00:00:00:00:02")
        self.assertEqual(flow_mod.match["eth_dst"], "00:00:00:00:00:01")
        self.assertEqual(flow_mod.instructions[0].actions[0].port, 1)

        self.assertIsInstance(packet_out, ofproto_v1_3_parser.OFPPacketOut)
        self.assertEqual(packet_out.actions[0].port, 1)
        self.assertEqual(packet_out.data, raw_frame)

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
        self.assertIsInstance(flow_mod, ofproto_v1_3_parser.OFPFlowMod)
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


if __name__ == "__main__":
    unittest.main()
