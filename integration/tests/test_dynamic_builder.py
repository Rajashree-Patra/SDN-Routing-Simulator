import subprocess
import sys
import unittest
from pathlib import Path

from integration.dynamic_topology_builder import (
    MAX_NODES,
    OPENFLOW_VERSION,
    build_mininet_spec,
    format_spec_summary,
    load_topology_json,
)

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "sample_topologies"


class DynamicTopologyBuilderTests(unittest.TestCase):
    def test_three_hosts_two_switches_sample_conversion(self):
        data = load_topology_json(SAMPLES_DIR / "three_hosts_two_switches.json")
        spec = build_mininet_spec(data)

        self.assertEqual(spec["controller"]["ip"], "127.0.0.1")
        self.assertEqual(spec["controller"]["port"], 6653)
        self.assertEqual(len(spec["hosts"]), 3)
        self.assertEqual(len(spec["switches"]), 2)
        self.assertEqual(len(spec["links"]), 4)
        self.assertEqual(spec["warnings"], [])

        # Verify unique valid IPs
        self.assertEqual(
            [h["ip"] for h in spec["hosts"]],
            ["10.0.0.1/24", "10.0.0.2/24", "10.0.0.3/24"],
        )
        # Verify unique DPIDs and OpenFlow 1.3
        self.assertEqual(
            [s["dpid"] for s in spec["switches"]],
            ["0000000000000001", "0000000000000002"],
        )
        self.assertTrue(all(s["protocols"] == OPENFLOW_VERSION for s in spec["switches"]))

        # Verify preserved connections mapped to Mininet names
        pairs = {(link["source"], link["target"]) for link in spec["links"]}
        self.assertEqual(
            pairs,
            {("h1", "s1"), ("h2", "s1"), ("s1", "s2"), ("s2", "h3")},
        )

        summary = format_spec_summary(spec)
        self.assertIn("h1 <- host-1", summary)
        self.assertIn("s1 <- switch-1", summary)

    def test_alternative_topology_edges_format(self):
        data = load_topology_json(SAMPLES_DIR / "star_two_switches.json")
        spec = build_mininet_spec(data)

        self.assertEqual(len(spec["hosts"]), 4)
        self.assertEqual(len(spec["switches"]), 2)
        self.assertEqual(len(spec["links"]), 5)
        self.assertEqual(spec["id_to_mn_name"]["host-4"], "h4")
        self.assertEqual(spec["mn_name_to_id"]["s2"], "switch-2")

    def test_supports_up_to_40_nodes_with_unique_ips_and_dpids(self):
        nodes = [
            {"id": f"switch-{i}", "type": "switch", "label": f"Switch {i}"}
            for i in range(1, 6)
        ] + [
            {"id": f"host-{i}", "type": "host", "label": f"Host {i}"}
            for i in range(1, 36)
        ]
        links = [
            {"source": f"switch-{i}", "target": f"switch-{i + 1}", "weight": 1}
            for i in range(1, 5)
        ] + [
            {"source": f"host-{i}", "target": f"switch-{(i - 1) % 5 + 1}", "weight": 1}
            for i in range(1, 36)
        ]
        self.assertEqual(len(nodes), MAX_NODES)

        spec = build_mininet_spec({"nodes": nodes, "links": links})
        self.assertEqual(len(spec["hosts"]), 35)
        self.assertEqual(len(spec["switches"]), 5)
        self.assertEqual(len({h["ip"] for h in spec["hosts"]}), 35)
        self.assertEqual(len({s["dpid"] for s in spec["switches"]}), 5)
        self.assertEqual(len({h["mn_name"] for h in spec["hosts"]}), 35)
        self.assertEqual(len({s["mn_name"] for s in spec["switches"]}), 5)

    def test_router_and_firewall_nodes_are_rejected_explicitly(self):
        for node_type in ("router", "firewall"):
            with self.subTest(node_type=node_type):
                payload = {
                    "nodes": [
                        {"id": "host-1", "type": "host", "label": "Host 1"},
                        {"id": f"{node_type}-1", "type": node_type, "label": f"{node_type.title()} 1"},
                    ],
                    "links": [
                        {"source": "host-1", "target": f"{node_type}-1", "weight": 1},
                    ],
                }
                with self.assertRaises(ValueError) as ctx:
                    build_mininet_spec(payload)

                self.assertIn(node_type, str(ctx.exception).lower())
                self.assertIn("not yet supported", str(ctx.exception).lower())

    def test_server_nodes_map_to_mininet_hosts_cleanly(self):
        payload = {
            "nodes": [
                {"id": "host-1", "type": "host", "label": "Host 1"},
                {"id": "switch-1", "type": "switch", "label": "Switch 1"},
                {"id": "server-1", "type": "server", "label": "Web Server"},
            ],
            "links": [
                {"source": "host-1", "target": "switch-1", "weight": 1},
                {"source": "switch-1", "target": "server-1", "weight": 1},
            ],
        }
        spec = build_mininet_spec(payload)
        self.assertEqual(len(spec["hosts"]), 2)
        self.assertEqual([h["mn_name"] for h in spec["hosts"]], ["h1", "h2"])
        self.assertEqual(spec["hosts"][1]["node_type"], "server")
        self.assertEqual(spec["hosts"][1]["ip"], "10.0.0.2/24")

    def test_switch_cycle_emits_warning(self):
        payload = {
            "nodes": [
                {"id": "switch-1", "type": "switch", "label": "Switch 1"},
                {"id": "switch-2", "type": "switch", "label": "Switch 2"},
                {"id": "switch-3", "type": "switch", "label": "Switch 3"},
            ],
            "links": [
                {"source": "switch-1", "target": "switch-2", "weight": 1},
                {"source": "switch-2", "target": "switch-3", "weight": 1},
                {"source": "switch-3", "target": "switch-1", "weight": 1},
            ],
        }
        spec = build_mininet_spec(payload)
        self.assertTrue(any("cycle" in w.lower() for w in spec["warnings"]))

    def test_validation_rejects_invalid_topologies(self):
        valid_nodes = [
            {"id": "h1", "type": "host", "label": "Host 1"},
            {"id": "s1", "type": "switch", "label": "Switch 1"},
        ]

        invalid_payloads = [
            None,
            {"nodes": [], "links": []},
            {"nodes": "not-a-list", "links": []},
            {"nodes": valid_nodes},
            {"nodes": valid_nodes, "links": "not-a-list"},
            {
                "nodes": [
                    {"id": f"h{i}", "type": "host", "label": f"H{i}"}
                    for i in range(41)
                ],
                "links": [],
            },
            {
                "nodes": [
                    {"id": "dup", "type": "host", "label": "One"},
                    {"id": "dup", "type": "switch", "label": "Two"},
                ],
                "links": [],
            },
            {
                "nodes": [{"id": "n1", "type": "firewall", "label": "FW"}],
                "links": [],
            },
            {
                "nodes": valid_nodes,
                "links": [{"source": "h1", "target": "missing", "weight": 1}],
            },
            {
                "nodes": valid_nodes,
                "links": [{"source": "h1", "target": "h1", "weight": 1}],
            },
            {
                "nodes": valid_nodes,
                "links": [
                    {"source": "h1", "target": "s1", "weight": 1},
                    {"source": "s1", "target": "h1", "weight": 2},
                ],
            },
            {
                "nodes": valid_nodes,
                "links": [{"source": "h1", "target": "s1", "weight": -5}],
            },
            {
                "nodes": valid_nodes,
                "links": [{"source": "h1", "target": "s1", "weight": True}],
            },
        ]

        for payload in invalid_payloads:
            with self.subTest(payload=str(payload)[:80]):
                with self.assertRaises(ValueError):
                    build_mininet_spec(payload)

    def test_cli_dry_run_on_both_sample_topologies(self):
        project_root = Path(__file__).resolve().parent.parent.parent
        for sample_name in (
            "three_hosts_two_switches.json",
            "star_two_switches.json",
        ):
            with self.subTest(sample=sample_name):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "integration.dynamic_mininet_runner",
                        "--topology",
                        str(SAMPLES_DIR / sample_name),
                        "--mode",
                        "dry-run",
                    ],
                    cwd=str(project_root),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, msg=result.stderr)
                self.assertIn("Controller: 127.0.0.1:6653", result.stdout)
                self.assertIn("OpenFlow13", result.stdout)


if __name__ == "__main__":
    unittest.main()
