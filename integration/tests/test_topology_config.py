import unittest

from integration.mininet_topology import (
    DEFAULT_CONTROLLER_IP,
    DEFAULT_CONTROLLER_PORT,
    OPENFLOW_VERSION,
    build_topology_spec,
    parse_args,
    parse_ping_packet_loss,
)


class MininetTopologyConfigTests(unittest.TestCase):
    def test_topology_spec_matches_phase_4b_requirements(self):
        spec = build_topology_spec()

        self.assertEqual(spec["controller"]["ip"], "127.0.0.1")
        self.assertEqual(spec["controller"]["port"], 6653)
        self.assertEqual(spec["switch"]["name"], "s1")
        self.assertEqual(spec["switch"]["protocols"], "OpenFlow13")
        self.assertEqual([h["name"] for h in spec["hosts"]], ["h1", "h2"])
        self.assertEqual(spec["links"], [("h1", "s1"), ("h2", "s1")])

    def test_parse_args_defaults(self):
        args = parse_args([])
        self.assertEqual(args.controller_ip, DEFAULT_CONTROLLER_IP)
        self.assertEqual(args.controller_port, DEFAULT_CONTROLLER_PORT)
        self.assertEqual(args.mode, "verify")
        self.assertEqual(args.ping_count, 4)

    def test_parse_args_cli_override(self):
        args = parse_args(
            ["--controller-ip", "127.0.0.2", "--controller-port", "6633", "--mode", "cli", "--ping-count", "2"]
        )
        self.assertEqual(args.controller_ip, "127.0.0.2")
        self.assertEqual(args.controller_port, 6633)
        self.assertEqual(args.mode, "cli")
        self.assertEqual(args.ping_count, 2)

    def test_parse_ping_packet_loss(self):
        ok_output = "4 packets transmitted, 4 received, 0% packet loss, time 3005ms"
        partial_output = "4 packets transmitted, 2 received, 50% packet loss, time 3005ms"
        bad_output = "ping: connect: Network is unreachable"

        self.assertEqual(parse_ping_packet_loss(ok_output), 0.0)
        self.assertEqual(parse_ping_packet_loss(partial_output), 50.0)
        self.assertIsNone(parse_ping_packet_loss(bad_output))

    def test_openflow_version_constant(self):
        self.assertEqual(OPENFLOW_VERSION, "OpenFlow13")


if __name__ == "__main__":
    unittest.main()
