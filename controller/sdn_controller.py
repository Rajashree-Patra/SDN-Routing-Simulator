"""OS-Ken OpenFlow 1.3 learning switch controller for SDN Routing Simulator.

Run using the system-installed OS-Ken manager (NOT the project venv):
    osken-manager --verbose controller/sdn_controller.py

This controller is intentionally separate from the Flask/NetworkX graph
simulation and does not require Mininet integration to start.
"""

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


class SDNLearningSwitchController(app_manager.OSKenApp):
    """OpenFlow 1.3 MAC-learning switch controller with structured logging."""

    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    # Default timeouts for learned unicast forwarding flows (seconds).
    FLOW_IDLE_TIMEOUT = 60
    FLOW_HARD_TIMEOUT = 0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.datapaths = {}
        self.logger.info(
            "SDNLearningSwitchController started (OpenFlow 1.3 / version=%s)",
            ofproto_v1_3.OFP_VERSION,
        )

    @staticmethod
    def _format_dpid(dpid):
        if isinstance(dpid, int):
            return f"{dpid:016x}"
        return str(dpid)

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

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        """Handle switch handshake completion and install table-miss flow."""
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        dpid = datapath.id

        self.datapaths[dpid] = datapath
        self.mac_to_port.setdefault(dpid, {})

        self.logger.info(
            "Switch connected: dpid=%s (total connected switches=%d)",
            self._format_dpid(dpid),
            len(self.datapaths),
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

    @set_ev_cls(ofp_event.EventOFPStateChange, [MAIN_DISPATCHER, DEAD_DISPATCHER])
    def state_change_handler(self, ev):
        """Track switch registration and clean up state on disconnect."""
        datapath = ev.datapath
        dpid = getattr(datapath, "id", None)
        if dpid is None:
            return

        if ev.state == MAIN_DISPATCHER:
            if dpid not in self.datapaths:
                self.datapaths[dpid] = datapath
                self.mac_to_port.setdefault(dpid, {})
                self.logger.info(
                    "Switch registered: dpid=%s (total connected switches=%d)",
                    self._format_dpid(dpid),
                    len(self.datapaths),
                )
        elif ev.state == DEAD_DISPATCHER:
            removed = self.datapaths.pop(dpid, None)
            self.mac_to_port.pop(dpid, None)
            if removed is not None:
                self.logger.info(
                    "Switch disconnected: dpid=%s (total connected switches=%d)",
                    self._format_dpid(dpid),
                    len(self.datapaths),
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

        # Ignore LLDP frames used for topology discovery to avoid MAC pollution.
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
            out_port = ofproto.OFPP_FLOOD
            is_known_dst = False
            self.logger.info(
                "Unknown destination MAC %s on switch dpid=%s; flooding packet",
                dst,
                self._format_dpid(dpid),
            )

        actions = [parser.OFPActionOutput(out_port)]

        # Install a unicast forwarding flow only when destination MAC is known.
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
                # Packet is already buffered and forwarded by the switch.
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
