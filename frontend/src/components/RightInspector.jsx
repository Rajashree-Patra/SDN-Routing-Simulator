import {
  ChevronLeft,
  ChevronRight,
  Play,
  RotateCcw,
  Route,
  ZapOff,
} from "lucide-react";

function RightInspector({
  collapsed,
  onToggleCollapse,
  nodes,
  edges,
  getNodeType,
  getNodeBaseLabel,
  getNodeLabel,
  // Routing & Simulation Controls
  source,
  destination,
  onChangeSource,
  onChangeDestination,
  onCalculateRoute,
  onCalculateAlternatives,
  packetAnimationEnabled,
  onTogglePacketAnimation,
  routeResult,
  availableRoutes,
  onHighlightRoute,
  onInstallLiveRoute,
  isLiveRunning,
  isBusy,
  isLiveBusy,
  // Graph failure controls
  selectedLinkKey,
  onChangeSelectedLinkKey,
  selectedSwitchId,
  onChangeSelectedSwitchId,
  onFailGraphLink,
  onRestoreGraphLink,
  onFailGraphSwitch,
  onRestoreGraphSwitch,
}) {
  if (collapsed) {
    return (
      <aside className="right-sidebar right-sidebar-collapsed">
        <button
          type="button"
          className="collapse-btn"
          onClick={onToggleCollapse}
          title="Expand Inspector & Routing"
          aria-label="Expand Inspector & Routing"
        >
          <ChevronLeft size={16} />
        </button>
      </aside>
    );
  }

  const switchNodes = nodes.filter((n) => getNodeType(n) === "switch");

  return (
    <aside className="right-sidebar" aria-label="Routing and Graph Simulation">
      <div className="sidebar-header-row">
        <span className="sidebar-section-title">DIJKSTRA ROUTING</span>
        <button
          type="button"
          className="collapse-btn"
          onClick={onToggleCollapse}
          title="Collapse Right Sidebar"
          aria-label="Collapse Right Sidebar"
        >
          <ChevronRight size={16} />
        </button>
      </div>

      <div className="inspector-form">
        <label htmlFor="inspector-source">Source Device</label>
        <select
          id="inspector-source"
          value={source}
          onChange={(e) => onChangeSource(e.target.value)}
        >
          <option value="">Select Source</option>
          {nodes.map((node) => (
            <option key={node.id} value={node.id}>
              {getNodeBaseLabel(node)}
              {node.data?.status === "down" ? " (DOWN)" : ""}
            </option>
          ))}
        </select>

        <label htmlFor="inspector-dest">Destination Device</label>
        <select
          id="inspector-dest"
          value={destination}
          onChange={(e) => onChangeDestination(e.target.value)}
        >
          <option value="">Select Destination</option>
          {nodes.map((node) => (
            <option key={node.id} value={node.id}>
              {getNodeBaseLabel(node)}
              {node.data?.status === "down" ? " (DOWN)" : ""}
            </option>
          ))}
        </select>

        <div className="inspector-btn-stack">
          <button
            type="button"
            className="primary-action-btn"
            disabled={isBusy}
            onClick={onCalculateRoute}
          >
            <Route size={14} />
            <span>Calculate Shortest Route</span>
          </button>
          <button
            type="button"
            className="secondary-action-btn"
            disabled={isBusy}
            onClick={onCalculateAlternatives}
          >
            <span>Find Alternative Routes</span>
          </button>
          <button
            type="button"
            className="secondary-action-btn"
            onClick={onTogglePacketAnimation}
          >
            <Play size={13} />
            <span>
              {packetAnimationEnabled
                ? "Pause Packet Animation"
                : "Start Packet Animation"}
            </span>
          </button>
        </div>

        {routeResult && (
          <div
            className={`inspector-route-box ${
              routeResult.error ? "inspector-route-error" : ""
            }`}
          >
            {routeResult.error ? (
              <p>{routeResult.error}</p>
            ) : (
              <>
                <div className="route-box-title">Shortest Path</div>
                <div className="route-box-path">
                  {routeResult.path.map((id) => getNodeLabel(id)).join(" → ")}
                </div>
                <div className="route-box-meta">
                  Cost: <strong>{routeResult.total_cost}</strong> · Hops:{" "}
                  <strong>{routeResult.hops}</strong>
                </div>
                {isLiveRunning && (
                  <button
                    type="button"
                    className="primary-action-btn"
                    disabled={isLiveBusy}
                    onClick={() => onInstallLiveRoute(routeResult.path)}
                  >
                    Apply Route to Live Mininet
                  </button>
                )}
              </>
            )}
          </div>
        )}

        {availableRoutes.length > 0 && (
          <div className="inspector-alt-list">
            <div className="route-box-title">
              Alternative Routes ({availableRoutes.length})
            </div>
            {availableRoutes.map((route, idx) => (
              <div key={idx} className="alt-route-item">
                <div className="route-box-path">
                  #{idx + 1}:{" "}
                  {route.path.map((id) => getNodeLabel(id)).join(" → ")}
                </div>
                <div className="route-box-meta">
                  Cost: {route.total_cost} · Hops: {route.hops}
                </div>
                <div className="alt-route-btns">
                  <button
                    type="button"
                    className="mini-btn"
                    onClick={() => onHighlightRoute(route.path)}
                  >
                    Highlight
                  </button>
                  {isLiveRunning && (
                    <button
                      type="button"
                      className="mini-btn mini-btn-accent"
                      disabled={isLiveBusy}
                      onClick={() => onInstallLiveRoute(route.path)}
                    >
                      Apply Live
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="sidebar-divider" />

      <div className="sidebar-header-row">
        <span className="sidebar-section-title">GRAPH FAILURE SIM</span>
      </div>

      <div className="inspector-form">
        <select
          aria-label="Select link for graph simulation"
          value={selectedLinkKey}
          onChange={(e) => onChangeSelectedLinkKey(e.target.value)}
        >
          <option value="">Select Link</option>
          {edges.map((edge) => {
            const key = [edge.source, edge.target].sort().join("::");
            const st = edge.data?.status === "down" ? "DOWN" : "UP";
            return (
              <option key={key} value={key}>
                {getNodeLabel(edge.source)} ↔ {getNodeLabel(edge.target)} [{st}]
              </option>
            );
          })}
        </select>
        <div className="inspector-pair-btns">
          <button
            type="button"
            className="danger-button"
            disabled={isBusy || !selectedLinkKey}
            onClick={onFailGraphLink}
          >
            <ZapOff size={13} />
            <span>Fail Link</span>
          </button>
          <button
            type="button"
            className="restore-button"
            disabled={isBusy || !selectedLinkKey}
            onClick={onRestoreGraphLink}
          >
            <RotateCcw size={13} />
            <span>Restore</span>
          </button>
        </div>

        <select
          aria-label="Select switch for graph simulation"
          value={selectedSwitchId}
          onChange={(e) => onChangeSelectedSwitchId(e.target.value)}
        >
          <option value="">Select Switch</option>
          {switchNodes.map((sw) => (
            <option key={sw.id} value={sw.id}>
              {getNodeBaseLabel(sw)} [{(sw.data?.status || "up").toUpperCase()}]
            </option>
          ))}
        </select>
        <div className="inspector-pair-btns">
          <button
            type="button"
            className="danger-button"
            disabled={isBusy || !selectedSwitchId}
            onClick={onFailGraphSwitch}
          >
            <ZapOff size={13} />
            <span>Fail Switch</span>
          </button>
          <button
            type="button"
            className="restore-button"
            disabled={isBusy || !selectedSwitchId}
            onClick={onRestoreGraphSwitch}
          >
            <RotateCcw size={13} />
            <span>Restore</span>
          </button>
        </div>
      </div>
    </aside>
  );
}

export default RightInspector;
