import { useState } from "react";

const LIVE_EVENT_LABELS = {
  live_route_installed: "Live Route",
  live_link_failed: "Link Down (Live)",
  live_link_restored: "Link Up (Live)",
  live_switch_failed: "Switch Down (Live)",
  live_switch_restored: "Switch Up (Live)",
  live_route_rerouted: "Auto-Rerouted (Live)",
  live_route_lost: "Route Lost (Live)",
};

const formatLiveTimestamp = (isoString) => {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleTimeString();
};

function LiveMininetPanel({
  liveStatus,
  liveMetrics,
  isLiveBusy,
  liveError,
  hasNodes,
  selectedSource,
  selectedDestination,
  activePath,
  installedLiveRoute,
  livePingResult,
  getNodeLabel,
  onRefreshStatus,
  onStartLive,
  onStopLive,
  onVerifyLive,
  onInstallActiveRoute,
  onPingPair,
  onFailLiveLink,
  onRestoreLiveLink,
  onFailLiveSwitch,
  onRestoreLiveSwitch,
}) {
  const [selectedLiveLinkKey, setSelectedLiveLinkKey] = useState("");
  const [selectedLiveSwitchId, setSelectedLiveSwitchId] = useState("");

  const state = liveStatus?.state || "bridge_offline";
  const isAvailable = Boolean(liveStatus?.available);
  const isRunning = Boolean(liveStatus?.running);
  const controllerReachable = Boolean(liveStatus?.controller?.reachable);
  const hosts = liveStatus?.hosts || [];
  const switches = liveStatus?.switches || [];
  const interSwitchLinks = liveStatus?.inter_switch_links || [];
  const connectedSet = new Set(liveStatus?.connected_switches || []);
  const warnings = liveStatus?.warnings || [];
  const lastVerify = liveStatus?.last_verify || null;

  const liveEvents = [...(liveMetrics?.event_history || [])].reverse();
  const rerouteCount = liveMetrics?.reroute_count ?? 0;
  const previousRoute = liveMetrics?.previous_route || null;
  const activeLivePath = liveMetrics?.active_route || null;
  const routeStatus = liveMetrics?.route_status || "none";

  const canApplyRoute =
    isRunning && Array.isArray(activePath) && activePath.length >= 3;
  const canPingPair =
    isRunning &&
    Boolean(selectedSource) &&
    Boolean(selectedDestination) &&
    selectedSource !== selectedDestination;

  const handleLinkClick = (action) => {
    const link = interSwitchLinks.find(
      (item) => `${item.source_id}::${item.target_id}` === selectedLiveLinkKey
    );
    if (!link) return;
    if (action === "fail") {
      onFailLiveLink(link.source_id, link.target_id);
    } else {
      onRestoreLiveLink(link.source_id, link.target_id);
    }
  };

  return (
    <section className="live-panel" aria-label="Live Mininet & OS-Ken Control">
      <div className="live-header">
        <div>
          <h3>Live Mininet &amp; OS-Ken Control</h3>
          <p className="live-disclaimer">
            Real Open vSwitch + OS-Ken OpenFlow 1.3 execution (
            {liveStatus?.metrics_source || "mininet_live"}) — separate from
            graph simulation. Stopping the network leaves OS-Ken running.
          </p>
        </div>

        <div className="live-badges">
          <span className={`live-state-badge state-${state}`}>
            {state.replace("_", " ").toUpperCase()}
          </span>
          {isAvailable && (
            <span
              className={`live-ctrl-badge ${
                controllerReachable ? "ctrl-up" : "ctrl-down"
              }`}
            >
              OS-Ken: {controllerReachable ? "REACHABLE" : "OFFLINE"}
            </span>
          )}
        </div>
      </div>

      <div className="live-actions">
        <button
          type="button"
          className="live-btn-start"
          disabled={isLiveBusy || !isAvailable || isRunning || !hasNodes}
          onClick={onStartLive}
        >
          Start Live Network
        </button>

        <button
          type="button"
          className="live-btn-start"
          disabled={isLiveBusy || !canApplyRoute}
          onClick={onInstallActiveRoute}
          title={
            canApplyRoute
              ? "Install OpenFlow 1.3 rules on OS-Ken for the active route"
              : "Start live Mininet and calculate a route first"
          }
        >
          Apply Route to Live Mininet
        </button>

        <button
          type="button"
          className="live-btn-verify"
          disabled={isLiveBusy || !canPingPair}
          onClick={onPingPair}
          title={
            canPingPair
              ? "Run real ICMP ping between selected Source and Destination hosts"
              : "Start live Mininet and select Source & Destination hosts"
          }
        >
          Ping Selected Hosts (Real)
        </button>

        <button
          type="button"
          className="live-btn-verify"
          disabled={isLiveBusy || !isRunning}
          onClick={onVerifyLive}
        >
          Run Live PingAll
        </button>

        <button
          type="button"
          className="danger-button"
          disabled={isLiveBusy || !isRunning}
          onClick={onStopLive}
        >
          Stop Live Network
        </button>

        <button
          type="button"
          className="metrics-refresh-btn"
          disabled={isLiveBusy}
          onClick={onRefreshStatus}
        >
          Refresh Live Status
        </button>
      </div>

      {isRunning && (
        <div className="live-failure-controls">
          <div className="live-failure-header">
            <h4>Real Mininet Failure &amp; Auto-Rerouting Controls</h4>
            <span className="live-real-badge">
              REAL REROUTES: {rerouteCount} | ROUTE:{" "}
              {routeStatus.toUpperCase()}
            </span>
          </div>

          <div className="simulation-controls">
            <div className="control-group">
              <label htmlFor="live-link-select">Link</label>
              <select
                id="live-link-select"
                value={selectedLiveLinkKey}
                onChange={(e) => setSelectedLiveLinkKey(e.target.value)}
              >
                <option value="">Select Inter-Switch Link</option>
                {interSwitchLinks.map((link) => {
                  const key = `${link.source_id}::${link.target_id}`;
                  return (
                    <option key={key} value={key}>
                      {link.source_mn_name} ↔ {link.target_mn_name} (
                      {getNodeLabel(link.source_id)} ↔{" "}
                      {getNodeLabel(link.target_id)}) [
                      {(link.status || "up").toUpperCase()}]
                    </option>
                  );
                })}
              </select>
              <button
                type="button"
                className="danger-button"
                disabled={isLiveBusy || !selectedLiveLinkKey}
                onClick={() => handleLinkClick("fail")}
              >
                Fail Live Link
              </button>
              <button
                type="button"
                className="restore-button"
                disabled={isLiveBusy || !selectedLiveLinkKey}
                onClick={() => handleLinkClick("restore")}
              >
                Restore Live Link
              </button>
            </div>

            <div className="control-group">
              <label htmlFor="live-switch-select">Switch</label>
              <select
                id="live-switch-select"
                value={selectedLiveSwitchId}
                onChange={(e) => setSelectedLiveSwitchId(e.target.value)}
              >
                <option value="">Select Live Switch</option>
                {switches.map((sw) => (
                  <option key={sw.id} value={sw.id}>
                    {sw.mn_name} ({sw.label}) [
                    {(sw.status || "up").toUpperCase()}]
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="danger-button"
                disabled={isLiveBusy || !selectedLiveSwitchId}
                onClick={() => onFailLiveSwitch(selectedLiveSwitchId)}
              >
                Fail Live Switch
              </button>
              <button
                type="button"
                className="restore-button"
                disabled={isLiveBusy || !selectedLiveSwitchId}
                onClick={() => onRestoreLiveSwitch(selectedLiveSwitchId)}
              >
                Restore Live Switch
              </button>
            </div>
          </div>

          {(previousRoute || activeLivePath) && (
            <div className="live-reroute-summary">
              {previousRoute && (
                <span>
                  <strong>Previous Route:</strong>{" "}
                  {previousRoute.map((id) => getNodeLabel(id)).join(" → ")}
                </span>
              )}
              {activeLivePath && (
                <span>
                  <strong>Current Live Route:</strong>{" "}
                  {activeLivePath.map((id) => getNodeLabel(id)).join(" → ")}
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {!isAvailable && (
        <div className="status-banner banner-info">
          {liveStatus?.error ||
            "Mininet bridge is offline. Start OS-Ken (./integration/start_controller.sh) and the bridge (./integration/start_mininet_service.sh) to enable live execution."}
        </div>
      )}

      {liveError && (
        <div className="status-banner banner-error">{liveError}</div>
      )}

      {warnings.map((warning, idx) => (
        <div key={idx} className="status-banner banner-warning">
          {warning}
        </div>
      ))}

      {installedLiveRoute && (
        <div className="live-route-card">
          <div className="live-route-header">
            <strong>
              Installed OpenFlow 1.3 Route (
              {installedLiveRoute.replaced ? "Replaced" : "Active"})
            </strong>
            <span className="live-real-badge">REAL OPENFLOW 1.3</span>
          </div>
          <p className="live-route-summary">
            {installedLiveRoute.path.map((id) => getNodeLabel(id)).join(" → ")}{" "}
            ({installedLiveRoute.src_ip} ↔ {installedLiveRoute.dst_ip}, Cost:{" "}
            {installedLiveRoute.total_cost})
          </p>
          <ul className="live-entity-list">
            {installedLiveRoute.hops.map((hop) => (
              <li key={hop.dpid}>
                <strong>{hop.mn_name}</strong> (<code>dpid:{hop.dpid}</code>):{" "}
                fwd port <code>{hop.forward_port}</code>, rev port{" "}
                <code>{hop.reverse_port}</code>
              </li>
            ))}
          </ul>
        </div>
      )}

      {livePingResult && (
        <div className="live-ping-card">
          <div className="live-route-header">
            <strong>
              Real Host-to-Host Ping ({livePingResult.source_mn_name} →{" "}
              {livePingResult.destination_mn_name})
            </strong>
            <span className="live-real-badge">REAL MININET PACKETS</span>
          </div>
          <div className="live-ping-metrics">
            <span>
              <strong>Loss:</strong> {livePingResult.packet_loss_percent ?? "—"}%
            </span>
            <span>
              <strong>RTT min/avg/max:</strong>{" "}
              {livePingResult.rtt_avg_ms !== null &&
              livePingResult.rtt_avg_ms !== undefined
                ? `${livePingResult.rtt_min_ms} / ${livePingResult.rtt_avg_ms} / ${livePingResult.rtt_max_ms} ms`
                : "—"}
            </span>
            <span>
              <strong>Status:</strong>{" "}
              {livePingResult.passed ? "PASSED" : "FAILED"}
            </span>
          </div>
          {Array.isArray(livePingResult.switch_flow_counters) &&
            livePingResult.switch_flow_counters.length > 0 && (
              <div className="live-counters-block">
                <strong>
                  Actual OVS OpenFlow Packet Counters (priority ≥ 10):
                </strong>
                <ul className="live-entity-list">
                  {livePingResult.switch_flow_counters.map((sw) => (
                    <li key={sw.dpid}>
                      <strong>{sw.mn_name}</strong> (<code>dpid:{sw.dpid}</code>
                      ): <strong>{sw.explicit_route_packets}</strong> packets (
                      {sw.explicit_route_bytes} bytes)
                    </li>
                  ))}
                </ul>
              </div>
            )}
        </div>
      )}

      {lastVerify && !livePingResult && (
        <div
          className={`status-banner ${
            lastVerify.passed ? "banner-success" : "banner-error"
          }`}
        >
          <strong>Live PingAll Result (Real Mininet):</strong>{" "}
          {lastVerify.message}
          {lastVerify.packet_loss_percent !== null &&
            lastVerify.packet_loss_percent !== undefined && (
              <span> ({lastVerify.packet_loss_percent}% loss)</span>
            )}
        </div>
      )}

      {isRunning && (
        <div className="live-details-grid">
          <div className="live-detail-card">
            <h4>Live Mininet Hosts ({hosts.length})</h4>
            {hosts.length === 0 ? (
              <p className="live-empty">No hosts deployed.</p>
            ) : (
              <ul className="live-entity-list">
                {hosts.map((host) => (
                  <li key={host.mn_name}>
                    <strong>{host.mn_name}</strong> ({host.label}) —{" "}
                    <code>{host.ip}</code>{" "}
                    {host.switch_mn_name && (
                      <span>
                        via {host.switch_mn_name}:port {host.switch_port}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="live-detail-card">
            <h4>Live OVS Switches ({switches.length})</h4>
            {switches.length === 0 ? (
              <p className="live-empty">No switches deployed.</p>
            ) : (
              <ul className="live-entity-list">
                {switches.map((sw) => {
                  const isDown = sw.status === "down";
                  const connected = connectedSet.has(sw.mn_name) && !isDown;
                  return (
                    <li key={sw.mn_name}>
                      <strong>{sw.mn_name}</strong> ({sw.label}) —{" "}
                      <code>dpid:{sw.dpid}</code>{" "}
                      <span
                        className={
                          isDown
                            ? "live-conn-down-err"
                            : connected
                            ? "live-conn-up"
                            : "live-conn-down"
                        }
                      >
                        [{isDown ? "DOWN" : connected ? "CONNECTED" : "WAITING"}]
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      )}

      {liveEvents.length > 0 && (
        <div className="event-history-section">
          <h4>Live Network Failure &amp; Rerouting Events ({liveEvents.length})</h4>
          <ul className="event-list">
            {liveEvents.map((event) => (
              <li key={event.id} className={`event-item event-${event.type}`}>
                <span className="event-badge">
                  {LIVE_EVENT_LABELS[event.type] || event.type}
                </span>
                <span className="event-message">{event.message}</span>
                <span className="event-time">
                  {formatLiveTimestamp(event.timestamp)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export default LiveMininetPanel;
