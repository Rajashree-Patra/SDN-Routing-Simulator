import {
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
} from "@xyflow/react";

function PacketEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  style,
  data,
  selected,
  markerEnd,
}) {
  const [edgePath, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });

  const weight = data?.weight ?? 1;
  const isDown = data?.status === "down";
  const isOnRoute = Boolean(data?.isOnRoute) && !isDown;
  const animatePacket = isOnRoute && Boolean(data?.animatePacket);
  const reverseDirection = Boolean(data?.reverseDirection);
  const hopDuration = 1.6;
  const hopIndex = data?.hopIndex ?? 0;

  return (
    <>
      <BaseEdge
        id={id}
        path={edgePath}
        style={{
          ...style,
          filter: isOnRoute
            ? "drop-shadow(0 0 6px rgba(59, 130, 246, 0.7))"
            : selected
            ? "drop-shadow(0 0 4px rgba(168, 85, 247, 0.6))"
            : undefined,
        }}
        markerEnd={markerEnd}
      />

      {animatePacket && (
        <g className="packet-marker" aria-hidden="true">
          <circle r="7" fill="rgba(56, 189, 248, 0.35)">
            <animateMotion
              dur={`${hopDuration}s`}
              begin={`${(hopIndex * 0.28) % hopDuration}s`}
              repeatCount="indefinite"
              path={edgePath}
              keyPoints={reverseDirection ? "1;0" : "0;1"}
              keyTimes="0;1"
              calcMode="linear"
            />
          </circle>
          <circle r="3.8" fill="#e0f2fe" stroke="#3b82f6" strokeWidth="1.5">
            <animateMotion
              dur={`${hopDuration}s`}
              begin={`${(hopIndex * 0.28) % hopDuration}s`}
              repeatCount="indefinite"
              path={edgePath}
              keyPoints={reverseDirection ? "1;0" : "0;1"}
              keyTimes="0;1"
              calcMode="linear"
            />
          </circle>
        </g>
      )}

      <EdgeLabelRenderer>
        <div
          className={`edge-label-badge ${
            isDown
              ? "edge-label-down"
              : isOnRoute
              ? "edge-label-active"
              : selected
              ? "edge-label-selected"
              : ""
          }`}
          style={{
            position: "absolute",
            transform: `translate(-50%, -50%) translate(${labelX}px,${labelY}px)`,
            pointerEvents: "none",
          }}
        >
          <span>{weight}</span>
          {isDown && <span className="edge-status-tag">DOWN</span>}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

export default PacketEdge;
