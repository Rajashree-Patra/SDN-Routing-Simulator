import { Handle, Position } from "@xyflow/react";
import { Monitor, Network, Router, Server, Shield } from "lucide-react";

const DEVICE_META = {
  host: {
    Icon: Monitor,
    tag: "HOST",
    accent: "#38bdf8",
    bg: "#0f293a",
  },
  server: {
    Icon: Server,
    tag: "SERVER",
    accent: "#818cf8",
    bg: "#1e1b4b",
  },
  switch: {
    Icon: Network,
    tag: "SWITCH",
    accent: "#c084fc",
    bg: "#2e1065",
  },
  router: {
    Icon: Router,
    tag: "ROUTER",
    accent: "#fb923c",
    bg: "#431407",
  },
  firewall: {
    Icon: Shield,
    tag: "FIREWALL",
    accent: "#fb7185",
    bg: "#4c0519",
  },
};

function DeviceNode({ id, data, selected }) {
  const nodeType = data?.nodeType || id.split("-")[0] || "host";
  const status = data?.status || "up";
  const isDown = status === "down";
  const baseLabel = data?.baseLabel || data?.label || id;
  const meta = DEVICE_META[nodeType] || DEVICE_META.host;
  const DeviceIcon = meta.Icon;

  return (
    <div
      className={`device-node device-type-${nodeType} ${
        isDown ? "device-node-down" : ""
      } ${selected ? "device-node-selected" : ""}`}
      style={{
        "--device-accent": meta.accent,
        "--device-bg": meta.bg,
      }}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="device-handle"
      />

      <div className="device-node-top">
        <span className="device-type-tag">{meta.tag}</span>
        <span
          className={`device-status-pill ${isDown ? "pill-down" : "pill-up"}`}
          title={`Status: ${status.toUpperCase()}`}
        >
          <span className="device-status-dot" />
          {isDown ? "DOWN" : "UP"}
        </span>
      </div>

      <div className="device-node-body">
        <div className="device-icon-wrap">
          <DeviceIcon size={20} strokeWidth={2} />
        </div>
        <div className="device-text">
          <div className="device-label">{baseLabel}</div>
          <div className="device-id">{id}</div>
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="device-handle"
      />
    </div>
  );
}

export default DeviceNode;
