import {
  Activity,
  BarChart3,
  Cpu,
  Layers,
  Radio,
  Settings,
  Workflow,
} from "lucide-react";

function TopNavBar({
  topologyName,
  onChangeTopologyName,
  topologyDirty,
  activeView,
  onNavigateView,
  liveStatus,
  onOpenSettings,
}) {
  const bridgeAvailable = Boolean(liveStatus?.available);
  const mininetRunning = Boolean(liveStatus?.running);
  const controllerConnected = Boolean(liveStatus?.controller?.reachable);

  return (
    <header className="soc-topbar">
      <div className="topbar-left">
        <div className="brand-emblem" aria-hidden="true">
          <svg
            width="22"
            height="22"
            viewBox="0 0 24 24"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
          >
            <defs>
              <linearGradient id="sdnLogoGrad" x1="2" y1="2" x2="22" y2="22" gradientUnits="userSpaceOnUse">
                <stop offset="0%" stopColor="#38bdf8" />
                <stop offset="55%" stopColor="#3b82f6" />
                <stop offset="100%" stopColor="#a855f7" />
              </linearGradient>
            </defs>
            <path
              d="M12 2.5L20 7V17L12 21.5L4 17V7L12 2.5Z"
              stroke="url(#sdnLogoGrad)"
              strokeWidth="1.7"
              strokeLinejoin="round"
            />
            <path
              d="M12 7.5L16.5 14.5H7.5L12 7.5Z"
              stroke="#93c5fd"
              strokeWidth="1.4"
              strokeLinejoin="round"
            />
            <circle cx="12" cy="7.5" r="1.9" fill="#38bdf8" />
            <circle cx="7.5" cy="14.5" r="1.9" fill="#60a5fa" />
            <circle cx="16.5" cy="14.5" r="1.9" fill="#a855f7" />
          </svg>
        </div>
        <div className="brand-text">
          <div className="brand-title">SDN ROUTING SIMULATOR</div>
          <div className="brand-workspace">
            <Layers size={11} className="workspace-icon" />
            <input
              type="text"
              className="workspace-name-input"
              value={topologyName}
              onChange={(e) => onChangeTopologyName(e.target.value)}
              aria-label="Topology workspace name"
              title="Topology workspace name"
              maxLength={40}
            />
            {topologyDirty && (
              <span className="topbar-unsaved-dot" title="Unsaved topology changes">
                UNSAVED
              </span>
            )}
          </div>
        </div>
      </div>

      <nav className="topbar-nav" aria-label="Primary sections">
        <button
          type="button"
          className={`nav-pill ${activeView === "designer" ? "nav-pill-active" : ""}`}
          onClick={() => onNavigateView("designer")}
        >
          <Workflow size={15} />
          <span>Network Designer</span>
        </button>
        <button
          type="button"
          className={`nav-pill ${activeView === "analytics" ? "nav-pill-active" : ""}`}
          onClick={() => onNavigateView("analytics")}
        >
          <BarChart3 size={15} />
          <span>Analytics</span>
        </button>
      </nav>

      <div className="topbar-telemetry">
        <span
          className={`soc-badge ${
            mininetRunning ? "badge-live" : "badge-sim"
          }`}
          title={
            mininetRunning
              ? "Live Mininet + OpenFlow 1.3 data plane active"
              : "Graph simulation mode (Mininet not running)"
          }
        >
          <Activity size={12} />
          {mininetRunning ? "LIVE" : "SIMULATION"}
        </span>

        <span
          className={`soc-badge ${
            bridgeAvailable
              ? mininetRunning
                ? "badge-running"
                : "badge-idle"
              : "badge-disconnected"
          }`}
          title="Mininet Bridge Service (127.0.0.1:5051)"
        >
          <Radio size={12} />
          Mininet:{" "}
          {!bridgeAvailable
            ? "DISCONNECTED"
            : mininetRunning
            ? "RUNNING"
            : "IDLE"}
        </span>

        <span
          className={`soc-badge ${
            controllerConnected ? "badge-connected" : "badge-disconnected"
          }`}
          title="OS-Ken OpenFlow 1.3 Controller (127.0.0.1:6653)"
        >
          <Cpu size={12} />
          OS-Ken: {controllerConnected ? "CONNECTED" : "DISCONNECTED"}
        </span>

        <button
          type="button"
          className="topbar-icon-btn"
          onClick={onOpenSettings}
          title="Settings & Preferences"
          aria-label="Open settings"
        >
          <Settings size={16} />
        </button>
      </div>
    </header>
  );
}

export default TopNavBar;
