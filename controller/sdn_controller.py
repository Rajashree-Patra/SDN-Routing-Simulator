"""OS-Ken OpenFlow 1.3 SDN controller for SDN Routing Simulator (Phases 4A + 5B).

Provides:
- OpenFlow 1.3 switch tracking, table-miss installation, and disconnect cleanup.
- Reactive MAC-learning forwarding (priority=1) for unrelated traffic.
- Authenticated, loopback-only (127.0.0.1:8080) HTTP control API using
  Python stdlib ThreadingHTTPServer (os_ken.app.wsgi is not assumed).
- Deterministic bidirectional IPv4 + ARP OpenFlow 1.3 flow installation
  (priority=10) along a Dijkstra/alternative path without ARP broadcast loops.
- Automatic rule replacement and switch-reconnection replay.

Run using system-installed OS-Ken (NOT ./venv):
    ./integration/start_controller.sh
"""

import hmac
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time

from os_ken.base import app_manager
from os_ken.controller import ofp_event
from os_ken.controller.handler import (
    CONFIG_DISPATCHER,
    DEAD_DISPATCHER,
    MAIN_DISPATCHER,
    set_ev_cls,
)
from os_ken.lib.packet import ether_types, ethernet, packet
from os_ken.ofproto import ofproto_v1_3

DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8080
ALLOWED_API_HOSTS = {"127.0.0.1"}
TOKEN_HEADER = "X-Controller-Token"
TOKEN_ENV_VAR = "OSKEN_CONTROLLER_TOKEN"
TOKEN_FILE_ENV_VAR = "OSKEN_CONTROLLER_TOKEN_FILE"
DEFAULT_TOKEN_FILE = Path.home() / ".sdn_osken_controller_token"
MAX_BODY_BYTES = 131072  # 128 KiB


def load_or_create_controller_token():
    """Load the controller API shared token, or generate one outside the repo."""
    env_token = os.environ.get(TOKEN_ENV_VAR, "").strip()
    if env_token:
        return env_token

    file_env = os.environ.get(TOKEN_FILE_ENV_VAR, "").strip()
    token_path = Path(file_env).expanduser() if file_env else DEFAULT_TOKEN_FILE

    if token_path.is_file():
        content = token_path.read_text(encoding="utf-8").strip()
        if content:
            return content

    token = secrets.token_urlsafe(32)
    token_path.write_text(token + "\n", encoding="utf-8")
    os.chmod(token_path, 0o600)
    return token


def _parse_dpid_int(dpid_value):
    """Convert hex string or int DPID into integer datapath ID."""
    if isinstance(dpid_value, int) and not isinstance(dpid_value, bool):
        if dpid_value < 0:
            raise ValueError(f"Invalid negative DPID: {dpid_value}")
        return dpid_value
    if isinstance(dpid_value, str) and dpid_value.strip():
        cleaned = dpid_value.strip().lower().removeprefix("0x")
        try:
            return int(cleaned, 16)
        except ValueError as exc:
            raise ValueError(f"Invalid hex DPID: '{dpid_value}'") from exc
    raise ValueError(f"Invalid DPID value: {dpid_value!r}")


class SDNLearningSwitchController(app_manager.OSKenApp):
    """OpenFlow 1.3 controller supporting MAC learning and explicit path rules."""

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    FLOW_IDLE_TIMEOUT = 60
    FLOW_HARD_TIMEOUT = 0
    EXPLICIT_ROUTE_PRIORITY = 10

    def __init__(self, *args, **kwargs):
        self._start_http = kwargs.pop("start_http_server", True)
        self._api_port = int(
            kwargs.pop(
                "api_port",
                os.environ.get("OSKEN_API_PORT", DEFAULT_API_PORT),
            )
        )
        self._api_token = kwargs.pop("api_token", None)

        super().__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        self._state_lock = threading.Lock()
        self.installed_paths = {}  # route_key -> route spec
        self.openflow_events = []  # recent switch/port OpenFlow events
        self._recent_floods = {}  # (dpid, src, dst, ethertype) -> monotonic timestamp

        # Flow stats wait tracking
        self._stats_lock = threading.Lock()
        self._pending_stats = {}  # (dpid, xid) -> {"event": Event, "flows": []}

        self._http_server = None
        self._http_thread = None

        self.logger.info(
            "SDNLearningSwitchController started (OpenFlow 1.3 / version=%s)",
            ofproto_v1_3.OFP_VERSION,
        )

        if self._start_http:
            token = self._api_token or load_or_create_controller_token()
            self._start_control_api(token=token, host=DEFAULT_API_HOST, port=self._api_port)

    @staticmethod
    def _format_dpid(dpid):
        if isinstance(dpid, int):
            return f"{dpid:016x}"
        return str(dpid)

    def _start_control_api(self, token, host=DEFAULT_API_HOST, port=DEFAULT_API_PORT):
        if host not in ALLOWED_API_HOSTS:
            raise ValueError(f"Refusing non-loopback controller API bind: {host}")
        if not token or not token.strip():
            raise ValueError("Controller API token must be non-empty")

        self._http_server = self.create_control_server(token=token, host=host, port=port)
        self._http_thread = threading.Thread(
            target=self._http_server.serve_forever,
            name="osken-control-api",
            daemon=True,
        )
        self._http_thread.start()
        actual_port = self._http_server.server_address[1]
        self.logger.info(
            "OS-Ken control API listening on http://%s:%d (auth required)",
            host,
            actual_port,
        )

    def close(self):
        if self._http_server is not None:
            self._http_server.shutdown()
            self._http_server.server_close()
            self._http_server = None
        super().close()

    def create_control_server(self, token, host=DEFAULT_API_HOST, port=DEFAULT_API_PORT):
        if host not in ALLOWED_API_HOSTS:
            raise ValueError(f"Refusing non-loopback bind host '{host}'")
        if not token or not token.strip():
            raise ValueError("Controller API token must be non-empty")

        expected_token = token.strip()
        controller = self

        class ControlRequestHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                controller.logger.debug("API %s - %s", self.client_address[0], fmt % args)

            def _send_json(self, payload, status_code=200):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _is_authorized(self):
                provided = self.headers.get(TOKEN_HEADER, "")
                return hmac.compare_digest(provided, expected_token)

            def _read_json(self):
                raw_len = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_len)
                except ValueError:
                    raise ValueError("Invalid Content-Length header")
                if length < 0 or length > MAX_BODY_BYTES:
                    raise ValueError("Request body size out of bounds")
                if length == 0:
                    return {}
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("Request body must be a JSON object")
                return data

            def do_GET(self):  # noqa: N802
                if not self._is_authorized():
                    self._send_json({"error": "Unauthorized"}, status_code=401)
                    return

                if self.path == "/status":
                    with controller._state_lock:
                        dpids = [
                            controller._format_dpid(d)
                            for d in sorted(controller.datapaths.keys())
                        ]
                        routes = list(controller.installed_paths.keys())
                        events = list(controller.openflow_events[-30:])
                    self._send_json({
                        "status": "ok",
                        "openflow_version": "OpenFlow13",
                        "connected_switches": dpids,
                        "installed_routes": routes,
                        "openflow_events": events,
                    })
                    return

                if self.path == "/events":
                    with controller._state_lock:
                        events = list(controller.openflow_events)
                    self._send_json({"events": events}, status_code=200)
                    return

                if self.path == "/flows":
                    self._send_json(controller.get_flows_snapshot(), status_code=200)
                    return

                self._send_json({"error": "Not found"}, status_code=404)

            def do_POST(self):  # noqa: N802
                if not self._is_authorized():
                    self._send_json({"error": "Unauthorized"}, status_code=401)
                    return

                try:
                    payload = self._read_json()
                    if self.path == "/routes/install":
                        result = controller.install_route(payload)
                        self._send_json(result, status_code=200)
                        return

                    if self.path == "/routes/clear":
                        route_key = payload.get("route_key")
                        result = controller.clear_routes(route_key=route_key)
                        self._send_json(result, status_code=200)
                        return

                    self._send_json({"error": "Not found"}, status_code=404)
                except LookupError as exc:
                    self._send_json({"error": str(exc)}, status_code=409)
                except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                    self._send_json({"error": str(exc)}, status_code=400)

        return ThreadingHTTPServer((host, port), ControlRequestHandler)

    def add_flow(
        self,
        datapath,
        priority,
        match,
        actions,
        buffer_id=None,
        idle_timeout=0,
        hard_timeout=0,
    ):
        """Install an OpenFlow 1.3 flow entry on the given switch datapath."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser

        instructions = [
            parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)
        ]

        mod_kwargs = {
            "datapath": datapath,
            "priority": priority,
            "match": match,
            "instructions": instructions,
            "idle_timeout": idle_timeout,
            "hard_timeout": hard_timeout,
        }
        if buffer_id is not None and buffer_id != ofproto.OFP_NO_BUFFER:
            mod_kwargs["buffer_id"] = buffer_id

        mod = parser.OFPFlowMod(**mod_kwargs)
        datapath.send_msg(mod)

        self.logger.info(
            "Flow installed on switch dpid=%s (priority=%s, idle_timeout=%s, "
            "buffer_id=%s, match=%s)",
            self._format_dpid(datapath.id),
            priority,
            idle_timeout,
            buffer_id if buffer_id is not None else ofproto.OFP_NO_BUFFER,
            match,
        )
        return mod

    def delete_flow(self, datapath, priority, match):
        """Delete matching OpenFlow 1.3 flow entries from the given switch."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        mod = parser.OFPFlowMod(
            datapath=datapath,
            command=ofproto.OFPFC_DELETE,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
            priority=priority,
            match=match,
        )
        datapath.send_msg(mod)
        return mod

    def _build_route_matches_and_install(self, datapath, src_ip, dst_ip, fwd_port, rev_port):
        """Install bidirectional IPv4 and ARP rules on one switch datapath."""
        parser = datapath.ofproto_parser
        prio = self.EXPLICIT_ROUTE_PRIORITY

        # IPv4 forward & reverse
        self.add_flow(
            datapath,
            priority=prio,
            match=parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=src_ip,
                ipv4_dst=dst_ip,
            ),
            actions=[parser.OFPActionOutput(fwd_port)],
        )
        self.add_flow(
            datapath,
            priority=prio,
            match=parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=dst_ip,
                ipv4_dst=src_ip,
            ),
            actions=[parser.OFPActionOutput(rev_port)],
        )

        # ARP forward & reverse along the exact path (avoids broadcast loops)
        self.add_flow(
            datapath,
            priority=prio,
            match=parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_ARP,
                arp_spa=src_ip,
                arp_tpa=dst_ip,
            ),
            actions=[parser.OFPActionOutput(fwd_port)],
        )
        self.add_flow(
            datapath,
            priority=prio,
            match=parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_ARP,
                arp_spa=dst_ip,
                arp_tpa=src_ip,
            ),
            actions=[parser.OFPActionOutput(rev_port)],
        )

    def _delete_route_flows_on_datapath(self, datapath, src_ip, dst_ip):
        parser = datapath.ofproto_parser
        prio = self.EXPLICIT_ROUTE_PRIORITY
        for match in (
            parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=src_ip,
                ipv4_dst=dst_ip,
            ),
            parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_IP,
                ipv4_src=dst_ip,
                ipv4_dst=src_ip,
            ),
            parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_ARP,
                arp_spa=src_ip,
                arp_tpa=dst_ip,
            ),
            parser.OFPMatch(
                eth_type=ether_types.ETH_TYPE_ARP,
                arp_spa=dst_ip,
                arp_tpa=src_ip,
            ),
        ):
            self.delete_flow(datapath, prio, match)

    def install_route(self, route_payload):
        """Validate and install bidirectional OpenFlow 1.3 path rules."""
        if not isinstance(route_payload, dict):
            raise ValueError("Route payload must be a JSON object")

        src_ip = route_payload.get("src_ip")
        dst_ip = route_payload.get("dst_ip")
        hops = route_payload.get("hops")

        if not isinstance(src_ip, str) or not src_ip.strip():
            raise ValueError("'src_ip' is required")
        if not isinstance(dst_ip, str) or not dst_ip.strip():
            raise ValueError("'dst_ip' is required")
        if src_ip == dst_ip:
            raise ValueError("'src_ip' and 'dst_ip' must be different")
        if not isinstance(hops, list) or len(hops) == 0:
            raise ValueError("'hops' must be a non-empty list")

        normalized_hops = []
        seen_dpids = set()
        for idx, hop in enumerate(hops):
            if not isinstance(hop, dict):
                raise ValueError(f"Hop at index {idx} must be an object")
            dpid_int = _parse_dpid_int(hop.get("dpid"))
            if dpid_int in seen_dpids:
                raise ValueError(f"Duplicate switch DPID in route hops: {self._format_dpid(dpid_int)}")
            seen_dpids.add(dpid_int)

            fwd_port = hop.get("forward_port")
            rev_port = hop.get("reverse_port")
            if (
                isinstance(fwd_port, bool)
                or not isinstance(fwd_port, int)
                or fwd_port <= 0
                or isinstance(rev_port, bool)
                or not isinstance(rev_port, int)
                or rev_port <= 0
            ):
                raise ValueError(
                    f"Hop at index {idx} requires positive integer 'forward_port' and 'reverse_port'"
                )
            normalized_hops.append({
                "dpid_int": dpid_int,
                "dpid": self._format_dpid(dpid_int),
                "forward_port": fwd_port,
                "reverse_port": rev_port,
            })

        route_key = route_payload.get("route_key") or f"{src_ip}->{dst_ip}"

        with self._state_lock:
            missing = [
                h["dpid"] for h in normalized_hops if h["dpid_int"] not in self.datapaths
            ]
            if missing:
                raise LookupError(
                    f"Switch(es) not connected to OS-Ken: {', '.join(missing)}"
                )

            previous = self.installed_paths.get(route_key)
            if previous:
                for prev_hop in previous["hops"]:
                    prev_dp = self.datapaths.get(prev_hop["dpid_int"])
                    if prev_dp is not None:
                        self._delete_route_flows_on_datapath(
                            prev_dp, previous["src_ip"], previous["dst_ip"]
                        )

            for hop in normalized_hops:
                dp = self.datapaths[hop["dpid_int"]]
                self._build_route_matches_and_install(
                    dp,
                    src_ip=src_ip,
                    dst_ip=dst_ip,
                    fwd_port=hop["forward_port"],
                    rev_port=hop["reverse_port"],
                )

            self.installed_paths[route_key] = {
                "route_key": route_key,
                "src_ip": src_ip,
                "dst_ip": dst_ip,
                "hops": normalized_hops,
            }

        self.logger.info(
            "Installed explicit route %s (%s <-> %s) across %d switch(es)",
            route_key,
            src_ip,
            dst_ip,
            len(normalized_hops),
        )

        return {
            "status": "installed",
            "route_key": route_key,
            "src_ip": src_ip,
            "dst_ip": dst_ip,
            "replaced": previous is not None,
            "switches_configured": len(normalized_hops),
            "hops": [
                {
                    "dpid": h["dpid"],
                    "forward_port": h["forward_port"],
                    "reverse_port": h["reverse_port"],
                }
                for h in normalized_hops
            ],
        }

    def clear_routes(self, route_key=None):
        """Remove explicit path rules from switches (preserves table-miss)."""
        cleared_keys = []
        with self._state_lock:
            keys_to_clear = (
                [route_key]
                if route_key and route_key in self.installed_paths
                else ([] if route_key else list(self.installed_paths.keys()))
            )
            for key in keys_to_clear:
                entry = self.installed_paths.pop(key)
                cleared_keys.append(key)
                for hop in entry["hops"]:
                    dp = self.datapaths.get(hop["dpid_int"])
                    if dp is not None:
                        self._delete_route_flows_on_datapath(
                            dp, entry["src_ip"], entry["dst_ip"]
                        )

        return {
            "status": "cleared",
            "cleared_routes": cleared_keys,
            "remaining_routes": list(self.installed_paths.keys()),
        }

    def get_flows_snapshot(self, timeout=2.0):
        """Query live OpenFlow 1.3 flow stats from all connected switches."""
        with self._state_lock:
            datapaths = list(self.datapaths.items())
            installed = {
                key: {
                    "src_ip": val["src_ip"],
                    "dst_ip": val["dst_ip"],
                    "hops": [
                        {
                            "dpid": h["dpid"],
                            "forward_port": h["forward_port"],
                            "reverse_port": h["reverse_port"],
                        }
                        for h in val["hops"]
                    ],
                }
                for key, val in self.installed_paths.items()
            }

        switches_flows = {}
        for dpid, datapath in datapaths:
            dpid_hex = self._format_dpid(dpid)
            parser = datapath.ofproto_parser
            req = parser.OFPFlowStatsRequest(datapath)
            event = threading.Event()

            # Ensure xid is allocated before sending so reply matching is race-free.
            datapath.set_xid(req)
            key = (dpid, req.xid)
            with self._stats_lock:
                self._pending_stats[key] = {"event": event, "flows": []}

            datapath.send_msg(req)
            received = event.wait(timeout=timeout)

            with self._stats_lock:
                entry = self._pending_stats.pop(key, {"flows": []})

            switches_flows[dpid_hex] = {
                "timed_out": not received,
                "flows": entry["flows"],
            }

        return {
            "installed_routes": installed,
            "switches": switches_flows,
        }

    @set_ev_cls(ofp_event.EventOFPFlowStatsReply, MAIN_DISPATCHER)
    def flow_stats_reply_handler(self, ev):
        msg = ev.msg
        dpid = msg.datapath.id
        key = (dpid, msg.xid)

        parsed_flows = []
        for stat in msg.body:
            actions = []
            for inst in stat.instructions:
                if hasattr(inst, "actions"):
                    for act in inst.actions:
                        actions.append(repr(act))
            parsed_flows.append({
                "table_id": stat.table_id,
                "priority": stat.priority,
                "packet_count": stat.packet_count,
                "byte_count": stat.byte_count,
                "match": dict(stat.match.items()) if hasattr(stat.match, "items") else str(stat.match),
                "actions": actions,
            })

        with self._stats_lock:
            pending = self._pending_stats.get(key)
            if pending is not None:
                pending["flows"].extend(parsed_flows)
                if not (msg.flags & ofproto_v1_3.OFPMPF_REPLY_MORE):
                    pending["event"].set()

    def _record_of_event(self, event_type, dpid, details=None):
        entry = {
            "id": len(self.openflow_events) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "type": event_type,
            "dpid": self._format_dpid(dpid),
            "details": details or {},
        }
        self.openflow_events.append(entry)
        if len(self.openflow_events) > 200:
            self.openflow_events = self.openflow_events[-200:]
        return entry

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status_handler(self, ev):
        """Log OpenFlow port up/down/delete events from connected switches."""
        msg = ev.msg
        dpid = msg.datapath.id
        ofproto = msg.datapath.ofproto
        reason = msg.reason
        desc = msg.desc

        if reason == ofproto.OFPPR_ADD:
            reason_str = "ADD"
        elif reason == ofproto.OFPPR_DELETE:
            reason_str = "DELETE"
        elif reason == ofproto.OFPPR_MODIFY:
            reason_str = "MODIFY"
        else:
            reason_str = str(reason)

        link_down = bool(desc.state & ofproto.OFPPS_LINK_DOWN)
        port_down = bool(desc.config & ofproto.OFPPC_PORT_DOWN)

        with self._state_lock:
            self._record_of_event(
                "port_status",
                dpid,
                {
                    "port_no": desc.port_no,
                    "name": desc.name.decode("utf-8", errors="replace")
                    if isinstance(desc.name, bytes)
                    else str(desc.name),
                    "reason": reason_str,
                    "link_down": link_down,
                    "port_down": port_down,
                },
            )

        self.logger.info(
            "OpenFlow PortStatus on switch dpid=%s: port=%s reason=%s link_down=%s port_down=%s",
            self._format_dpid(dpid),
            desc.port_no,
            reason_str,
            link_down,
            port_down,
        )

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        """Handle switch handshake completion, table-miss flow, and route replay."""
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id

        with self._state_lock:
            self.datapaths[dpid] = datapath
            self.mac_to_port.setdefault(dpid, {})
            total_switches = len(self.datapaths)
            paths_to_replay = list(self.installed_paths.values())
            self._record_of_event("switch_connected", dpid)

        self.logger.info(
            "Switch connected: dpid=%s (total connected switches=%d)",
            self._format_dpid(dpid),
            total_switches,
        )

        # Table-miss entry: send unmatched packets to the controller.
        match = parser.OFPMatch()
        actions = [
            parser.OFPActionOutput(
                ofproto.OFPP_CONTROLLER,
                ofproto.OFPCML_NO_BUFFER,
            )
        ]
        self.add_flow(datapath, priority=0, match=match, actions=actions)

        # Replay any active explicit Dijkstra routes involving this switch.
        for route_entry in paths_to_replay:
            for hop in route_entry["hops"]:
                if hop["dpid_int"] == dpid:
                    self._build_route_matches_and_install(
                        datapath,
                        src_ip=route_entry["src_ip"],
                        dst_ip=route_entry["dst_ip"],
                        fwd_port=hop["forward_port"],
                        rev_port=hop["reverse_port"],
                    )
                    self.logger.info(
                        "Replayed route %s on reconnected switch dpid=%s",
                        route_entry["route_key"],
                        self._format_dpid(dpid),
                    )

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def state_change_handler(self, ev):
        """Track switch registration and clean up state on disconnect."""
        datapath = ev.datapath
        dpid = getattr(datapath, "id", None)
        if dpid is None:
            return

        if ev.state == MAIN_DISPATCHER:
            with self._state_lock:
                if dpid not in self.datapaths:
                    self.datapaths[dpid] = datapath
                    self.mac_to_port.setdefault(dpid, {})
                    self.logger.info(
                        "Switch registered: dpid=%s (total connected switches=%d)",
                        self._format_dpid(dpid),
                        len(self.datapaths),
                    )
        elif ev.state == DEAD_DISPATCHER:
            with self._state_lock:
                removed = self.datapaths.pop(dpid, None)
                self.mac_to_port.pop(dpid, None)
                total = len(self.datapaths)
                if removed is not None:
                    self._record_of_event("switch_disconnected", dpid)
            if removed is not None:
                self.logger.info(
                    "Switch disconnected: dpid=%s (total connected switches=%d)",
                    self._format_dpid(dpid),
                    total,
                )

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        """Learn source MAC addresses, install flows, and forward packets."""
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match["in_port"]
        dpid = datapath.id

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None:
            return

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        src = eth.src
        dst = eth.dst

        mac_table = self.mac_to_port.setdefault(dpid, {})
        previous_port = mac_table.get(src)
        mac_table[src] = in_port

        self.logger.info(
            "Packet-in on switch dpid=%s: in_port=%s src=%s dst=%s "
            "ethertype=0x%04x buffer_id=%s",
            self._format_dpid(dpid),
            in_port,
            src,
            dst,
            eth.ethertype,
            msg.buffer_id,
        )

        if previous_port != in_port:
            self.logger.info(
                "Learned MAC on switch dpid=%s: %s -> port %s",
                self._format_dpid(dpid),
                src,
                in_port,
            )

        if dst in mac_table:
            out_port = mac_table[dst]
            if out_port == in_port:
                self.logger.info(
                    "Skipping loopback forward on switch dpid=%s: "
                    "dst=%s already on in_port=%s",
                    self._format_dpid(dpid),
                    dst,
                    in_port,
                )
                return
            is_known_dst = True
        else:
            # Suppress repeated broadcast/unknown-unicast floods on cyclic topologies.
            now = time.monotonic()
            flood_key = (dpid, src, dst, eth.ethertype)
            last_flood = self._recent_floods.get(flood_key)
            if last_flood is not None and (now - last_flood) < 1.0:
                return
            if len(self._recent_floods) > 1000:
                self._recent_floods.clear()
            self._recent_floods[flood_key] = now

            out_port = ofproto.OFPP_FLOOD
            is_known_dst = False
            self.logger.info(
                "Unknown destination MAC %s on switch dpid=%s; flooding packet",
                dst,
                self._format_dpid(dpid),
            )

        actions = [parser.OFPActionOutput(out_port)]

        if is_known_dst:
            match = parser.OFPMatch(
                in_port=in_port,
                eth_dst=dst,
                eth_src=src,
            )
            if msg.buffer_id != ofproto.OFP_NO_BUFFER:
                self.add_flow(
                    datapath,
                    priority=1,
                    match=match,
                    actions=actions,
                    buffer_id=msg.buffer_id,
                    idle_timeout=self.FLOW_IDLE_TIMEOUT,
                    hard_timeout=self.FLOW_HARD_TIMEOUT,
                )
                return

            self.add_flow(
                datapath,
                priority=1,
                match=match,
                actions=actions,
                idle_timeout=self.FLOW_IDLE_TIMEOUT,
                hard_timeout=self.FLOW_HARD_TIMEOUT,
            )

        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data,
        )
        datapath.send_msg(out)
