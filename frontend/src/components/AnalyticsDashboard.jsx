const formatTimeShort = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour12: false });
};

const formatBytes = (bytes) => {
  if (!Number.isFinite(bytes) || bytes < 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
};

function SvgLineChart({ data, valueKey, unit, stroke = "#22c55e", label }) {
  const width = 460;
  const height = 140;
  const padX = 36;
  const padY = 18;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const valid = data
    .map((d, idx) => ({ idx, val: d[valueKey], ts: d.timestamp }))
    .filter((d) => typeof d.val === "number" && Number.isFinite(d.val));

  if (valid.length === 0) {
    return (
      <div className="analytics-empty-chart">
        No real {label.toLowerCase()} samples recorded in this session yet.
      </div>
    );
  }

  const maxVal = Math.max(...valid.map((d) => d.val), 0.001);
  const minVal = Math.min(...valid.map((d) => d.val), 0);
  const span = Math.max(maxVal - minVal, 0.001);

  const points = valid.map((d, i) => {
    const x =
      valid.length === 1
        ? padX + innerW / 2
        : padX + (i / (valid.length - 1)) * innerW;
    const y = padY + innerH - ((d.val - minVal) / span) * innerH;
    return { x, y, val: d.val, ts: d.ts };
  });

  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="analytics-svg"
      role="img"
      aria-label={`${label} trend chart`}
    >
      <line
        x1={padX}
        y1={padY}
        x2={padX}
        y2={height - padY}
        stroke="#334155"
        strokeWidth="1"
      />
      <line
        x1={padX}
        y1={height - padY}
        x2={width - padX}
        y2={height - padY}
        stroke="#334155"
        strokeWidth="1"
      />
      <text x={padX - 6} y={padY + 4} textAnchor="end" fill="#94a3b8" fontSize="10">
        {maxVal.toFixed(2)}
      </text>
      <text x={padX - 6} y={height - padY} textAnchor="end" fill="#94a3b8" fontSize="10">
        {minVal.toFixed(2)}
      </text>
      {valid.length > 1 && (
        <polyline
          fill="none"
          stroke={stroke}
          strokeWidth="2.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={polyline}
        />
      )}
      {points.map((p, i) => (
        <g key={i}>
          <circle cx={p.x} cy={p.y} r="3.5" fill={stroke} />
          <title>
            {formatTimeShort(p.ts)}: {p.val} {unit}
          </title>
        </g>
      ))}
      <text x={width - padX} y={padY - 4} textAnchor="end" fill="#94a3b8" fontSize="10">
        {unit}
      </text>
    </svg>
  );
}

function SvgBarChart({ data, valueKey, labelKey, unit, fill = "#a78bfa", label }) {
  const width = 460;
  const height = 140;
  const padX = 36;
  const padY = 20;
  const innerW = width - padX * 2;
  const innerH = height - padY * 2;

  const valid = data.filter(
    (d) => typeof d[valueKey] === "number" && Number.isFinite(d[valueKey])
  );

  if (valid.length === 0) {
    return (
      <div className="analytics-empty-chart">
        No real {label.toLowerCase()} samples recorded in this session yet.
      </div>
    );
  }

  const maxVal = Math.max(...valid.map((d) => d[valueKey]), 0.001);
  const slotW = innerW / valid.length;
  const barW = Math.min(48, slotW * 0.65);

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="analytics-svg"
      role="img"
      aria-label={`${label} bar chart`}
    >
      <line
        x1={padX}
        y1={height - padY}
        x2={width - padX}
        y2={height - padY}
        stroke="#334155"
        strokeWidth="1"
      />
      <text x={padX - 6} y={padY + 4} textAnchor="end" fill="#94a3b8" fontSize="10">
        {maxVal.toFixed(1)}
      </text>
      {valid.map((d, i) => {
        const val = d[valueKey];
        const barH = Math.max(2, (val / maxVal) * innerH);
        const x = padX + i * slotW + (slotW - barW) / 2;
        const y = height - padY - barH;
        const shortLabel = labelKey ? d[labelKey] : `#${i + 1}`;
        return (
          <g key={i}>
            <rect x={x} y={y} width={barW} height={barH} rx="3" fill={fill} />
            <text
              x={x + barW / 2}
              y={height - 6}
              textAnchor="middle"
              fill="#94a3b8"
              fontSize="9"
            >
              {shortLabel}
            </text>
            <title>
              {shortLabel}: {val} {unit}
            </title>
          </g>
        );
      })}
      <text x={width - padX} y={padY - 4} textAnchor="end" fill="#94a3b8" fontSize="10">
        {unit}
      </text>
    </svg>
  );
}

function AnalyticsDashboard({
  analytics,
  telemetry,
  isLiveRunning,
  isBusy,
  autoRefresh,
  selectedSource,
  selectedDestination,
  analyticsError,
  onToggleAutoRefresh,
  onRefresh,
  onMeasureThroughput,
  onResetSession,
}) {
  const summary = analytics?.summary || {};
  const methods = analytics?.measurement_methods || {};
  const latencySamples = analytics?.latency_samples || [];
  const throughputSamples = analytics?.throughput_samples || [];
  const comparisons = [...(analytics?.comparisons || [])].reverse().slice(0, 12);
  const counters = telemetry?.switch_flow_counters || [];

  const maxSwitchPackets = Math.max(
    ...counters.map((sw) => sw.explicit_route_packets || 0),
    1
  );

  const canRunIperf =
    isLiveRunning &&
    Boolean(selectedSource) &&
    Boolean(selectedDestination) &&
    selectedSource !== selectedDestination;

  return (
    <section
      className="analytics-dashboard"
      aria-label="Real-Time Network Analytics & Performance Evaluation"
    >
      <div className="analytics-header">
        <div>
          <h3>Real-Time Analytics &amp; Performance Evaluation</h3>
          <p className="analytics-subtitle">
            Session <code>{analytics?.session_id || "—"}</code> · Real Mininet /
            OVS / iperf3 measurements only (<code>is_simulated: false</code>).
            Missing data is never fabricated.
          </p>
        </div>

        <div className="analytics-toolbar">
          <button
            type="button"
            className="live-btn-verify"
            disabled={isBusy || !canRunIperf}
            onClick={onMeasureThroughput}
            title={
              canRunIperf
                ? "Run a 3-second real TCP throughput test with iperf3"
                : "Start live Mininet and select Source & Destination hosts"
            }
          >
            Measure Throughput (iperf3)
          </button>

          <button
            type="button"
            className={`metrics-refresh-btn ${
              autoRefresh ? "analytics-toggle-on" : ""
            }`}
            onClick={onToggleAutoRefresh}
          >
            Auto-Refresh: {autoRefresh ? "ON (3s)" : "OFF"}
          </button>

          <button
            type="button"
            className="metrics-refresh-btn"
            disabled={isBusy}
            onClick={onRefresh}
          >
            Refresh
          </button>

          <button
            type="button"
            className="danger-button"
            disabled={isBusy}
            onClick={onResetSession}
          >
            Reset Session
          </button>
        </div>
      </div>

      {analyticsError && (
        <div className="status-banner banner-error">{analyticsError}</div>
      )}

      {telemetry?.error && !telemetry?.counters_available && (
        <div className="status-banner banner-warning">{telemetry.error}</div>
      )}

      <div className="analytics-kpi-row">
        <div className="analytics-kpi">
          <span className="metric-label">Availability</span>
          <strong>
            {summary.availability_percent !== null &&
            summary.availability_percent !== undefined
              ? `${summary.availability_percent}%`
              : "—"}
          </strong>
          <small className="analytics-method">{methods.availability || "topology_ratio"}</small>
        </div>

        <div className="analytics-kpi">
          <span className="metric-label">Avg Latency (RTT)</span>
          <strong>
            {summary.avg_latency_ms !== null &&
            summary.avg_latency_ms !== undefined
              ? `${summary.avg_latency_ms} ms`
              : "—"}
          </strong>
          <small className="analytics-method">{methods.latency || "mininet_icmp_ping"}</small>
        </div>

        <div className="analytics-kpi">
          <span className="metric-label">Avg Throughput</span>
          <strong>
            {summary.avg_throughput_mbps !== null &&
            summary.avg_throughput_mbps !== undefined
              ? `${summary.avg_throughput_mbps} Mbps`
              : "—"}
          </strong>
          <small className="analytics-method">{methods.throughput || "iperf3_tcp"}</small>
        </div>

        <div className="analytics-kpi">
          <span className="metric-label">Avg Reroute Time</span>
          <strong>
            {summary.avg_reroute_time_ms !== null &&
            summary.avg_reroute_time_ms !== undefined
              ? `${summary.avg_reroute_time_ms} ms`
              : "—"}
          </strong>
          <small className="analytics-method">
            {summary.reroute_count ?? 0} reroute(s)
          </small>
        </div>

        <div className="analytics-kpi">
          <span className="metric-label">Link / Switch Failures</span>
          <strong>
            {summary.link_failures ?? 0} / {summary.switch_failures ?? 0}
          </strong>
          <small className="analytics-method">
            {summary.routes_lost ?? 0} route lost
          </small>
        </div>

        <div className="analytics-kpi">
          <span className="metric-label">Explicit Route Traffic</span>
          <strong>
            {telemetry?.counters_available
              ? `${telemetry.total_explicit_packets} pkts`
              : "—"}
          </strong>
          <small className="analytics-method">
            {telemetry?.counters_available
              ? formatBytes(telemetry.total_explicit_bytes)
              : methods.packet_and_byte_counters || "ovs_ofctl_dump_flows"}
          </small>
        </div>
      </div>

      <div className="analytics-charts-grid">
        <div className="analytics-panel">
          <div className="analytics-panel-head">
            <h4>Latency Trend (ICMP Ping)</h4>
            <span className="analytics-source-tag">mininet_icmp_ping</span>
          </div>
          <SvgLineChart
            data={latencySamples}
            valueKey="rtt_avg_ms"
            unit="ms"
            stroke="#22c55e"
            label="latency"
          />
        </div>

        <div className="analytics-panel">
          <div className="analytics-panel-head">
            <h4>Throughput Trend (TCP iperf3)</h4>
            <span className="analytics-source-tag">iperf3_tcp</span>
          </div>
          <SvgBarChart
            data={throughputSamples.map((s, i) => ({
              ...s,
              shortLabel: `T${i + 1}`,
            }))}
            valueKey="throughput_mbps"
            labelKey="shortLabel"
            unit="Mbps"
            fill="#a78bfa"
            label="throughput"
          />
        </div>
      </div>

      <div className="analytics-charts-grid">
        <div className="analytics-panel">
          <div className="analytics-panel-head">
            <h4>Per-Switch OpenFlow Counters (priority ≥ 10)</h4>
            <span className="analytics-source-tag">ovs_ofctl_dump_flows</span>
          </div>
          {counters.length === 0 ? (
            <p className="analytics-empty-text">
              Start live Mininet to monitor actual Open vSwitch packet and byte counters.
            </p>
          ) : (
            <div className="analytics-counter-bars">
              {counters.map((sw) => {
                const pct = Math.round(
                  ((sw.explicit_route_packets || 0) / maxSwitchPackets) * 100
                );
                return (
                  <div key={sw.dpid} className="counter-bar-row">
                    <span className="counter-bar-name">
                      <strong>{sw.mn_name}</strong>
                    </span>
                    <div className="counter-bar-track">
                      <div
                        className="counter-bar-fill"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                    <span className="counter-bar-val">
                      {sw.explicit_route_packets} pkts ·{" "}
                      {formatBytes(sw.explicit_route_bytes)}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="analytics-panel">
          <div className="analytics-panel-head">
            <h4>Route &amp; Failure Performance Comparison</h4>
            <span className="analytics-source-tag">session_history</span>
          </div>
          {comparisons.length === 0 ? (
            <p className="analytics-empty-text">
              Run real Ping or iperf3 tests before and after route changes or
              failures to compare performance here.
            </p>
          ) : (
            <div className="analytics-table-wrap">
              <table className="analytics-table">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Phase</th>
                    <th>Route</th>
                    <th>Hops</th>
                    <th>RTT (ms)</th>
                    <th>Loss</th>
                    <th>Throughput</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisons.map((row, idx) => (
                    <tr key={idx}>
                      <td>{formatTimeShort(row.timestamp)}</td>
                      <td>
                        <span className="phase-pill">{row.phase}</span>
                      </td>
                      <td className="route-cell">{row.route_label}</td>
                      <td>{row.hops ?? "—"}</td>
                      <td>{row.rtt_avg_ms ?? "—"}</td>
                      <td>
                        {row.packet_loss_percent !== null &&
                        row.packet_loss_percent !== undefined
                          ? `${row.packet_loss_percent}%`
                          : "—"}
                      </td>
                      <td>
                        {row.throughput_mbps !== null &&
                        row.throughput_mbps !== undefined
                          ? `${row.throughput_mbps} Mbps`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

export default AnalyticsDashboard;
