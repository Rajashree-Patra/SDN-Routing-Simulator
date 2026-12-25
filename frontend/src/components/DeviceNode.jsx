import { Handle, Position } from "@xyflow/react";
import { DEVICE_META } from "../utils/deviceMeta";

function DeviceNode({ id, data, selected }) {
  const nodeType = data?.nodeType || id.split("-")[0] || "host";
  const status = data?.status || "up";
  const isDown = status === "down";
  const baseLabel = data?.baseLabel || data?.label || id;
  const meta = DEVICE_META[nodeType] || DEVICE_META.host;
  const DeviceIcon = meta.Icon;

  return (
    <div
      className={`floating-device device-type-${nodeType} ${
        isDown ? "floating-device-down" : ""
      } ${selected ? "floating-device-selected" : ""}`}
      style={{
        "--device-accent": meta.accent,
        "--device-glow": meta.glow,
      }}
    >
      <Handle
        type="target"
        position={Position.Top}
        className="device-handle"
      />
      <Handle
        type="target"
        position={Position.Left}
        id="left-target"
        className="device-handle"
      />

      <div className="floating-icon-stage">
        <div className="floating-icon-halo">
          <DeviceIcon size={30} strokeWidth={1.85} />
        </div>
        <span
          className={`floating-status-dot ${isDown ? "dot-down" : "dot-up"}`}
          title={`${baseLabel}: ${status.toUpperCase()}`}
        />
      </div>

      <div className="floating-caption">
        <div className="floating-label" title={baseLabel}>
          {baseLabel}
        </div>
        <div className="floating-sub">
          <span className="floating-id">{id}</span>
          {isDown && <span className="floating-down-tag">DOWN</span>}
        </div>
      </div>

      <Handle
        type="source"
        position={Position.Bottom}
        className="device-handle"
      />
      <Handle
        type="source"
        position={Position.Right}
        id="right-source"
        className="device-handle"
      />
    </div>
  );
}

export default DeviceNode;
