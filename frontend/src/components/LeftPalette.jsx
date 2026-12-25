import {
  ChevronLeft,
  ChevronRight,
  Copy,
  Monitor,
  Network,
  Pencil,
  Router,
  Server,
  Shield,
  Sliders,
  Trash2,
} from "lucide-react";
import { DEVICE_META } from "../utils/deviceMeta";

const PALETTE_DEVICES = [
  {
    type: "host",
    name: "Host / PC",
    desc: "End-user workstation",
    Icon: Monitor,
    accent: "#38bdf8",
    liveSupported: true,
  },
  {
    type: "server",
    name: "Server",
    desc: "Compute / app host",
    Icon: Server,
    accent: "#a855f7",
    liveSupported: true,
  },
  {
    type: "switch",
    name: "Switch",
    desc: "OpenFlow 1.3 OVS",
    Icon: Network,
    accent: "#22d3ee",
    liveSupported: true,
  },
  {
    type: "router",
    name: "Router",
    desc: "L3 router (Sim only)",
    Icon: Router,
    accent: "#f59e0b",
    liveSupported: false,
  },
  {
    type: "firewall",
    name: "Firewall",
    desc: "Security gate (Sim only)",
    Icon: Shield,
    accent: "#fb7185",
    liveSupported: false,
  },
];

function LeftPalette({
  collapsed,
  onToggleCollapse,
  onAddNode,
  nodeCount,
  edgeCount,
  isBusy,
  selectedNode,
  edges,
  liveStatus,
  getNodeType,
  getNodeBaseLabel,
  getNodeLabel,
  onRenameNode,
  onDuplicateNode,
  onDeleteNode,
}) {
  const handleDragStart = (event, deviceType) => {
    event.dataTransfer.setData("application/sdn-device-type", deviceType);
    event.dataTransfer.effectAllowed = "move";
  };

  if (collapsed) {
    return (
      <aside className="left-sidebar left-sidebar-collapsed">
        <button
          type="button"
          className="collapse-btn"
          onClick={onToggleCollapse}
          title="Expand Device Palette"
          aria-label="Expand Device Palette"
        >
          <ChevronRight size={16} />
        </button>
      </aside>
    );
  }

  return (
    <aside className="left-sidebar" aria-label="Network Components">
      <div className="sidebar-header-row">
        <span className="sidebar-section-title">NETWORK DEVICES</span>
        <button
          type="button"
          className="collapse-btn"
          onClick={onToggleCollapse}
          title="Collapse Left Sidebar"
          aria-label="Collapse Left Sidebar"
        >
          <ChevronLeft size={16} />
        </button>
      </div>
      <p className="sidebar-subhint">Drag onto canvas or click to add</p>

      <div className="device-palette-list">
        {PALETTE_DEVICES.map((item) => {
          const IconComp = item.Icon;
          return (
            <button
              key={item.type}
              type="button"
              draggable={!isBusy}
              disabled={isBusy}
              onDragStart={(e) => handleDragStart(e, item.type)}
              onClick={() => onAddNode(item.type)}
              className="palette-device-item"
              style={{ "--item-accent": item.accent }}
              title={`Click or drag to add ${item.name}`}
            >
              <span className="palette-device-icon">
                <IconComp size={20} strokeWidth={1.9} />
              </span>
              <span className="palette-device-meta">
                <span className="palette-device-name">{item.name}</span>
                <span className="palette-device-desc">{item.desc}</span>
              </span>
            </button>
          );
        })}
      </div>

      <div className="sidebar-divider" />

      <div className="sidebar-header-row">
        <span className="sidebar-section-title">DEVICE INSPECTOR</span>
      </div>

      {(() => {
        if (!selectedNode) {
          return (
            <div className="inspector-empty">
              <Sliders size={20} className="inspector-empty-icon" />
              <p>
                Select any device on the canvas to inspect properties, live OVS
                ports, neighbors, or rename/duplicate/delete it.
              </p>
            </div>
          );
        }

        const nodeType = getNodeType(selectedNode);
        const meta = DEVICE_META[nodeType] || DEVICE_META.host;
        const DeviceIcon = meta.Icon || Sliders;
        const liveHost = (liveStatus?.hosts || []).find(
          (h) => h.id === selectedNode.id
        );
        const liveSwitch = (liveStatus?.switches || []).find(
          (s) => s.id === selectedNode.id
        );
        const connectedEdges = (edges || []).filter(
          (e) => e.source === selectedNode.id || e.target === selectedNode.id
        );

        return (
          <div className="inspector-card">
            <div className="inspector-hero">
              <div
                className="inspector-icon-badge"
                style={{
                  "--device-accent": meta.accent,
                  "--device-glow": meta.glow,
                }}
              >
                <DeviceIcon size={24} strokeWidth={1.9} />
              </div>
              <div className="inspector-hero-text">
                <div className="inspector-name">
                  {getNodeBaseLabel(selectedNode)}
                </div>
                <div className="inspector-sub">
                  <code>{selectedNode.id}</code> · {meta.tag}
                </div>
              </div>
              <span
                className={`device-status-pill ${
                  selectedNode.data?.status === "down" ? "pill-down" : "pill-up"
                }`}
              >
                {(selectedNode.data?.status || "up").toUpperCase()}
              </span>
            </div>

            <div className="inspector-kv-list">
              {liveHost && (
                <>
                  <div className="inspector-kv">
                    <span>Live IP</span>
                    <code>{liveHost.ip}</code>
                  </div>
                  <div className="inspector-kv">
                    <span>Live MAC</span>
                    <code>{liveHost.mac}</code>
                  </div>
                  <div className="inspector-kv">
                    <span>Switch / Port</span>
                    <code>
                      {liveHost.switch_mn_name
                        ? `${liveHost.switch_mn_name} (p${liveHost.switch_port})`
                        : "Unlinked"}
                    </code>
                  </div>
                </>
              )}

              {liveSwitch && (
                <>
                  <div className="inspector-kv">
                    <span>Mininet</span>
                    <code>{liveSwitch.mn_name}</code>
                  </div>
                  <div className="inspector-kv">
                    <span>OVS DPID</span>
                    <code>{liveSwitch.dpid}</code>
                  </div>
                </>
              )}

              <div className="inspector-kv">
                <span>Neighbors ({connectedEdges.length})</span>
                <span className="inspector-neighbors">
                  {connectedEdges.length === 0
                    ? "None"
                    : connectedEdges
                        .map((e) => {
                          const nbr =
                            e.source === selectedNode.id ? e.target : e.source;
                          return `${getNodeLabel(nbr)} (w:${e.data?.weight ?? 1})`;
                        })
                        .join(", ")}
                </span>
              </div>
            </div>

            <div className="inspector-actions">
              <button
                type="button"
                className="inspector-btn"
                onClick={() => onRenameNode(selectedNode.id)}
                title="Rename Device"
              >
                <Pencil size={12} />
                <span>Rename</span>
              </button>
              <button
                type="button"
                className="inspector-btn"
                onClick={() => onDuplicateNode(selectedNode.id)}
                title="Duplicate Device"
              >
                <Copy size={12} />
                <span>Duplicate</span>
              </button>
              <button
                type="button"
                className="inspector-btn inspector-btn-danger"
                onClick={() => onDeleteNode(selectedNode.id)}
                title="Delete Device (Del)"
              >
                <Trash2 size={12} />
                <span>Delete</span>
              </button>
            </div>
          </div>
        );
      })()}

      <div className="sidebar-divider" />

      <div className="sidebar-stats-footer">
        <div className="stat-mini">
          <span>Devices</span>
          <strong>{nodeCount}</strong>
        </div>
        <div className="stat-mini">
          <span>Links</span>
          <strong>{edgeCount}</strong>
        </div>
      </div>
    </aside>
  );
}

export default LeftPalette;
