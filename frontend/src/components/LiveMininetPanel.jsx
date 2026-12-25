function LiveMininetPanel({
  liveStatus,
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
}) {
  const state = liveStatus?.state || "bridge_offline";
  const isAvailable = Boolean(liveStatus?.available);
  const isRunning = Boolean(liveStatus?.running);
  const controllerReachable = Boolean(liveStatus?.controller?.reachable);
  const hosts = liveStatus?.hosts || [];
  const switches = liveStatus?.switches || [];
  const connectedSet = new Set(liveStatus?.connected_switches || []);
  const warnings = liveStatus?.warnings || [];
  const lastVerify = liveStatus?.last_verify || null;

  const canApplyRoute =
    isRunning && Array.isArray(activePath) && activePath.length >= 3;
  const canPingPair =
    isRunning &&
    Boolean(selectedSource) &&
    Boolean(selectedDestination) &&
    selectedSource !== selectedDestination;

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
                  const connected = connectedSet.has(sw.mn_name);
                  return (
                    <li key={sw.mn_name}>
                      <strong>{sw.mn_name}</strong> ({sw.label}) —{" "}
                      <code>dpid:{sw.dpid}</code>{" "}
                      <span
                        className={
                          connected ? "live-conn-up" : "live-conn-down"
                        }
                      >
                        [{connected ? "CONNECTED" : "WAITING"}]
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

export default LiveMininetPanel;
