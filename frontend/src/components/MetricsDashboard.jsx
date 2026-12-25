const EVENT_LABELS = {
  link_failed: "Link Down",
  link_restored: "Link Up",
  switch_failed: "Switch Down",
  switch_restored: "Switch Up",
  route_rerouted: "Rerouted",
  route_lost: "Route Lost",
};

const formatTimestamp = (isoString) => {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString();
};

function MetricsDashboard({ metrics, getNodeLabel, onRefresh }) {
  const routeStatus = metrics?.route_status || "none";
  const activeRoute = metrics?.active_route || null;
  const totalCost = metrics?.total_cost;
  const hops = metrics?.hops;
  const rerouteCount = metrics?.reroute_count ?? 0;
  const eventHistory = metrics?.event_history || [];
  const summary = metrics?.topology_summary || {};

  const formattedRoute =
    activeRoute && activeRoute.length > 0
      ? activeRoute.map((nodeId) => getNodeLabel(nodeId)).join(" → ")
      : routeStatus === "unreachable"
      ? "Unreachable (no active path)"
      : "None selected";

  const recentEvents = [...eventHistory].reverse();

  return (
    <section className="metrics-dashboard" aria-label="Simulated Network Metrics">
      <div className="metrics-header">
        <div>
          <h3>Network Metrics Dashboard</h3>
          <p className="metrics-disclaimer">
            Simulated graph metrics ({metrics?.metrics_source || "graph_simulation"})
            — not live Mininet/OpenFlow telemetry.
          </p>
        </div>
        <div className="metrics-header-actions">
          <span className="simulated-badge">SIMULATED METRICS</span>
          <button
            type="button"
            className="metrics-refresh-btn"
            onClick={onRefresh}
          >
            Refresh
          </button>
        </div>
      </div>

      <div className="metrics-grid">
        <div className="metric-card">
          <span className="metric-label">Route Status</span>
          <strong className={`metric-value status-${routeStatus}`}>
            {routeStatus.toUpperCase()}
          </strong>
        </div>

        <div className="metric-card">
          <span className="metric-label">Total Cost</span>
          <strong className="metric-value">
            {totalCost !== null && totalCost !== undefined ? totalCost : "—"}
          </strong>
        </div>

        <div className="metric-card">
          <span className="metric-label">Hops</span>
          <strong className="metric-value">
            {hops !== null && hops !== undefined ? hops : "—"}
          </strong>
        </div>

        <div className="metric-card">
          <span className="metric-label">Reroute Count</span>
          <strong className="metric-value">{rerouteCount}</strong>
        </div>

        <div className="metric-card">
          <span className="metric-label">Failed Switches</span>
          <strong
            className={`metric-value ${
              (summary.failed_switch_count ?? 0) > 0 ? "value-danger" : ""
            }`}
          >
            {summary.failed_switch_count ?? 0} / {summary.total_switches ?? 0}
          </strong>
        </div>

        <div className="metric-card">
          <span className="metric-label">Failed Links</span>
          <strong
            className={`metric-value ${
              (summary.failed_link_count ?? 0) > 0 ? "value-danger" : ""
            }`}
          >
            {summary.failed_link_count ?? 0} / {summary.total_links ?? 0}
          </strong>
        </div>
      </div>

      <div className="active-route-banner">
        <span className="metric-label">Active Route</span>
        <span
          className={`active-route-path ${
            routeStatus === "unreachable" ? "value-danger" : ""
          }`}
        >
          {formattedRoute}
        </span>
      </div>

      <div className="event-history-section">
        <h4>Failure &amp; Recovery Event History ({recentEvents.length})</h4>
        {recentEvents.length === 0 ? (
          <p className="event-empty">
            No simulation events recorded yet. Fail or restore a link or switch
            to view live rerouting history.
          </p>
        ) : (
          <ul className="event-list">
            {recentEvents.map((event) => (
              <li key={event.id} className={`event-item event-${event.type}`}>
                <span className="event-badge">
                  {EVENT_LABELS[event.type] || event.type}
                </span>
                <span className="event-message">{event.message}</span>
                <span className="event-time">
                  {formatTimestamp(event.timestamp)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

export default MetricsDashboard;
