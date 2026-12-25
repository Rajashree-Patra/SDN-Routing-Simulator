import { useCallback, useEffect, useState } from "react";
import { Monitor, Network, Router, Server, Shield } from "lucide-react";

import {
  ReactFlow,
  Background,
  Controls,
  MiniMap,
  addEdge,
  useNodesState,
  useEdgesState,
} from "@xyflow/react";

import "@xyflow/react/dist/style.css";
import "./App.css";

import {
  saveTopology as apiSaveTopology,
  clearTopology as apiClearTopology,
  calculateShortestRoute,
  calculateAlternativeRoutes,
  failLink as apiFailLink,
  restoreLink as apiRestoreLink,
  failSwitch as apiFailSwitch,
  restoreSwitch as apiRestoreSwitch,
  getMetrics as apiGetMetrics,
  getLiveStatus as apiGetLiveStatus,
  startLiveNetwork as apiStartLiveNetwork,
  stopLiveNetwork as apiStopLiveNetwork,
  verifyLiveNetwork as apiVerifyLiveNetwork,
  installLiveRoute as apiInstallLiveRoute,
  pingLivePair as apiPingLivePair,
  getLiveMetrics as apiGetLiveMetrics,
  failLiveLink as apiFailLiveLink,
  restoreLiveLink as apiRestoreLiveLink,
  failLiveSwitch as apiFailLiveSwitch,
  restoreLiveSwitch as apiRestoreLiveSwitch,
  getLiveAnalytics as apiGetLiveAnalytics,
  resetLiveAnalytics as apiResetLiveAnalytics,
  getLiveTelemetry as apiGetLiveTelemetry,
  measureLiveThroughput as apiMeasureLiveThroughput,
} from "./api";
import PacketEdge from "./components/PacketEdge";
import DeviceNode from "./components/DeviceNode";
import MetricsDashboard from "./components/MetricsDashboard";
import LiveMininetPanel from "./components/LiveMininetPanel";
import AnalyticsDashboard from "./components/AnalyticsDashboard";

const NODE_TYPES = {
  deviceNode: DeviceNode,
};

const EDGE_TYPES = {
  packetEdge: PacketEdge,
};

const NODE_PLACEMENT = {
  startX: 40,
  startY: 40,
  stepX: 165,
  stepY: 95,
  columns: 5,
  minClearanceX: 140,
  minClearanceY: 82,
};

const getChangeList = (changes) => {
  if (Array.isArray(changes)) return changes;
  if (changes && typeof changes.toArray === "function") {
    return changes.toArray();
  }
  return [];
};

const hasPositionCollision = (candidate, existingNodes) =>
  existingNodes.some(
    (node) =>
      Math.abs((node.position?.x ?? 0) - candidate.x) <
        NODE_PLACEMENT.minClearanceX &&
      Math.abs((node.position?.y ?? 0) - candidate.y) <
        NODE_PLACEMENT.minClearanceY
  );

const findNextAvailablePosition = (existingNodes) => {
  const maxRows = 20;

  for (let row = 0; row < maxRows; row += 1) {
    for (let col = 0; col < NODE_PLACEMENT.columns; col += 1) {
      const candidate = {
        x: NODE_PLACEMENT.startX + col * NODE_PLACEMENT.stepX,
        y: NODE_PLACEMENT.startY + row * NODE_PLACEMENT.stepY,
      };

      if (!hasPositionCollision(candidate, existingNodes)) {
        return candidate;
      }
    }
  }

  return {
    x: NODE_PLACEMENT.startX + (existingNodes.length % NODE_PLACEMENT.columns) * NODE_PLACEMENT.stepX,
    y: NODE_PLACEMENT.startY + Math.floor(existingNodes.length / NODE_PLACEMENT.columns) * NODE_PLACEMENT.stepY,
  };
};

let nodeCounters = {
  host: 1,
  server: 1,
  switch: 1,
  router: 1,
  firewall: 1,
};

const makeEdgeKey = (a, b) => [a, b].sort().join("::");

const getNodeType = (node) => node.data?.nodeType || node.id.split("-")[0];

const getNodeBaseLabel = (node) => node.data?.baseLabel || node.data?.label || node.id;

const buildEdgeStyle = (isDown, isOnRoute) => {
  if (isDown) {
    return {
      stroke: "#ef4444",
      strokeWidth: 2.5,
      strokeDasharray: "6 4",
      opacity: 0.85,
    };
  }

  if (isOnRoute) {
    return {
      stroke: "#22c55e",
      strokeWidth: 4,
      opacity: 1,
    };
  }

  return {
    stroke: "#64748b",
    strokeWidth: 1.5,
    opacity: 1,
  };
};

const findRouteHop = (path, edgeSource, edgeTarget) => {
  if (!path || path.length < 2) return null;

  for (let i = 0; i < path.length - 1; i += 1) {
    if (path[i] === edgeSource && path[i + 1] === edgeTarget) {
      return { hopIndex: i, reverseDirection: false };
    }
    if (path[i] === edgeTarget && path[i + 1] === edgeSource) {
      return { hopIndex: i, reverseDirection: true };
    }
  }

  return null;
};

function App() {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  const [source, setSource] = useState("");
  const [destination, setDestination] = useState("");

  const [selectedLinkKey, setSelectedLinkKey] = useState("");
  const [selectedSwitchId, setSelectedSwitchId] = useState("");

  const [routeResult, setRouteResult] = useState(null);
  const [availableRoutes, setAvailableRoutes] = useState([]);
  const [activePath, setActivePath] = useState(null);
  const [packetAnimationEnabled, setPacketAnimationEnabled] = useState(true);

  const [metrics, setMetrics] = useState(null);
  const [liveStatus, setLiveStatus] = useState(null);
  const [liveMetrics, setLiveMetrics] = useState(null);
  const [liveAnalytics, setLiveAnalytics] = useState(null);
  const [liveTelemetry, setLiveTelemetry] = useState(null);
  const [analyticsAutoRefresh, setAnalyticsAutoRefresh] = useState(true);
  const [analyticsError, setAnalyticsError] = useState(null);
  const [liveError, setLiveError] = useState(null);
  const [isLiveBusy, setIsLiveBusy] = useState(false);
  const [installedLiveRoute, setInstalledLiveRoute] = useState(null);
  const [livePingResult, setLivePingResult] = useState(null);
  const [activeBottomTab, setActiveBottomTab] = useState("live");
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const [statusMessage, setStatusMessage] = useState(null);
  const [topologyDirty, setTopologyDirty] = useState(false);
  const [isClearing, setIsClearing] = useState(false);
  const [isSimulating, setIsSimulating] = useState(false);

  const getNodeLabel = useCallback(
    (nodeId) => {
      const node = nodes.find((item) => item.id === nodeId);
      return node ? getNodeBaseLabel(node) : nodeId;
    },
    [nodes]
  );

  const showStatus = (text, tone = "info") => {
    setStatusMessage({ text, tone });
  };

  const applyVisualState = useCallback(
    (path, failedLinkSet, failedSwitchSet, animatePacket) => {
      setNodes((currentNodes) =>
        currentNodes.map((node) => {
          const type = getNodeType(node);
          const baseLabel = getNodeBaseLabel(node);
          const isDown = failedSwitchSet.has(node.id);
          const status = isDown ? "down" : "up";

          return {
            ...node,
            type: "deviceNode",
            data: {
              ...node.data,
              nodeType: type,
              baseLabel,
              status,
              label: isDown ? `${baseLabel} (DOWN)` : baseLabel,
            },
          };
        })
      );

      setEdges((currentEdges) =>
        currentEdges.map((edge) => {
          const linkIsDown =
            failedLinkSet.has(makeEdgeKey(edge.source, edge.target)) ||
            failedSwitchSet.has(edge.source) ||
            failedSwitchSet.has(edge.target);
          const explicitDown = failedLinkSet.has(
            makeEdgeKey(edge.source, edge.target)
          );
          const hopInfo = linkIsDown
            ? null
            : findRouteHop(path, edge.source, edge.target);
          const isOnRoute = Boolean(hopInfo);
          const status = explicitDown ? "down" : "up";

          return {
            ...edge,
            type: "packetEdge",
            animated: false,
            style: buildEdgeStyle(linkIsDown, isOnRoute),
            data: {
              ...edge.data,
              weight: edge.data?.weight ?? 1,
              status,
              isOnRoute,
              animatePacket: animatePacket && isOnRoute,
              hopIndex: hopInfo?.hopIndex ?? 0,
              reverseDirection: hopInfo?.reverseDirection ?? false,
            },
          };
        })
      );
    },
    [setEdges, setNodes]
  );

  const refreshMetrics = useCallback(async () => {
    try {
      const response = await apiGetMetrics();
      setMetrics(response.data);
      return response.data;
    } catch (error) {
      console.error("Failed to fetch metrics:", error);
      return null;
    }
  }, []);

  const refreshAnalytics = useCallback(async () => {
    try {
      const [analyticsRes, telemetryRes] = await Promise.all([
        apiGetLiveAnalytics(),
        apiGetLiveTelemetry(),
      ]);
      setLiveAnalytics(analyticsRes.data);
      setLiveTelemetry(telemetryRes.data);
      setAnalyticsError(null);
    } catch (error) {
      setAnalyticsError(
        error.response?.data?.error ||
          "Unable to fetch real-time analytics from backend."
      );
    }
  }, []);

  const refreshLiveStatus = useCallback(async () => {
    try {
      const [statusRes, metricsRes, analyticsRes, telemetryRes] =
        await Promise.all([
          apiGetLiveStatus(),
          apiGetLiveMetrics().catch(() => null),
          apiGetLiveAnalytics().catch(() => null),
          apiGetLiveTelemetry().catch(() => null),
        ]);
      setLiveStatus(statusRes.data);
      if (metricsRes) setLiveMetrics(metricsRes.data);
      if (analyticsRes) setLiveAnalytics(analyticsRes.data);
      if (telemetryRes) setLiveTelemetry(telemetryRes.data);
      setLiveError(null);
      return statusRes.data;
    } catch (error) {
      const message =
        error.response?.data?.error ||
        "Unable to query live Mininet status from backend.";
      setLiveStatus(error.response?.data || null);
      setLiveError(message);
      return null;
    }
  }, []);

  // Periodic lightweight telemetry refresh only when a live network is running
  useEffect(() => {
    if (!analyticsAutoRefresh || !liveStatus?.running) {
      return undefined;
    }

    const intervalId = setInterval(() => {
      Promise.all([apiGetLiveAnalytics(), apiGetLiveTelemetry()])
        .then(([analyticsRes, telemetryRes]) => {
          setLiveAnalytics(analyticsRes.data);
          setLiveTelemetry(telemetryRes.data);
          setAnalyticsError(null);
        })
        .catch(() => {
          // Keep existing snapshot; explicit refresh surfaces errors.
        });
    }, 3000);

    return () => clearInterval(intervalId);
  }, [analyticsAutoRefresh, liveStatus?.running]);

  useEffect(() => {
    let active = true;

    apiGetMetrics()
      .then((response) => {
        if (active) {
          setMetrics(response.data);
        }
      })
      .catch((error) => {
        console.error("Failed to fetch initial metrics:", error);
      });

    apiGetLiveStatus()
      .then((response) => {
        if (active) {
          setLiveStatus(response.data);
        }
      })
      .catch((error) => {
        if (active) {
          setLiveStatus(error.response?.data || null);
        }
      });

    return () => {
      active = false;
    };
  }, []);

  // Keep edge packet animation in sync when toggle changes
  useEffect(() => {
    setEdges((currentEdges) =>
      currentEdges.map((edge) => ({
        ...edge,
        data: {
          ...edge.data,
          animatePacket: packetAnimationEnabled && Boolean(edge.data?.isOnRoute),
        },
      }))
    );
  }, [packetAnimationEnabled, setEdges]);

  const getFailureSetsFromMetrics = (metricsData) => {
    const failedSwitches = new Set(
      metricsData?.topology_summary?.failed_switches || []
    );
    const failedLinks = new Set(
      (metricsData?.topology_summary?.failed_links || []).map((link) =>
        makeEdgeKey(link.source, link.target)
      )
    );
    return { failedLinks, failedSwitches };
  };

  // Highlight a selected route without clearing current failure visuals
  const highlightRoute = useCallback(
    (path) => {
      setActivePath(path);

      const { failedLinks, failedSwitches } =
        getFailureSetsFromMetrics(metrics);

      applyVisualState(path, failedLinks, failedSwitches, packetAnimationEnabled);
    },
    [applyVisualState, metrics, packetAnimationEnabled]
  );

  const syncTopology = async () => {
    const response = await apiSaveTopology({
      nodes: nodes.map((node) => ({
        id: node.id,
        type: getNodeType(node),
        label: getNodeBaseLabel(node),
      })),
      edges: edges.map((edge) => ({
        source: edge.source,
        target: edge.target,
        weight: edge.data?.weight ?? 1,
      })),
    });

    setTopologyDirty(false);
    applyVisualState(null, new Set(), new Set(), packetAnimationEnabled);
    setActivePath(null);
    await refreshMetrics();
    return response;
  };

  // Only sync topology to backend when graph structure/weights actually changed
  const ensureTopologySynced = async () => {
    if (!topologyDirty) {
      return;
    }

    const hasFailures =
      (metrics?.topology_summary?.failed_link_count ?? 0) > 0 ||
      (metrics?.topology_summary?.failed_switch_count ?? 0) > 0;

    if (hasFailures) {
      showStatus(
        "Topology changes were saved to the backend, resetting prior simulated failures.",
        "warning"
      );
    }

    await syncTopology();
  };

  // Wrap React Flow change handlers to track structural edits
  // (@xyflow/react v13 passes a Changeset object rather than a plain array)
  const handleNodesChange = useCallback(
    (changes) => {
      const removedIds = getChangeList(changes)
        .filter((change) => change.type === "remove")
        .map((change) => change.id);

      if (removedIds.length > 0) {
        setTopologyDirty(true);
        setRouteResult(null);
        setAvailableRoutes([]);
        setActivePath(null);
        if (removedIds.includes(source)) setSource("");
        if (removedIds.includes(destination)) setDestination("");
        if (removedIds.includes(selectedSwitchId)) setSelectedSwitchId("");
      }

      onNodesChange(changes);
    },
    [destination, onNodesChange, selectedSwitchId, source]
  );

  const handleEdgesChange = useCallback(
    (changes) => {
      const hasRemoval = getChangeList(changes).some(
        (change) => change.type === "remove"
      );

      if (hasRemoval) {
        setTopologyDirty(true);
        setRouteResult(null);
        setAvailableRoutes([]);
        setActivePath(null);
      }

      onEdgesChange(changes);
    },
    [onEdgesChange]
  );

  // Calculate shortest route (preserves active failure states when topology is unchanged)
  const calculateRoute = async () => {
    if (!source || !destination) {
      alert("Please select both source and destination nodes!");
      return;
    }

    if (source === destination) {
      alert("Source and destination cannot be the same!");
      return;
    }

    try {
      await ensureTopologySynced();
      const response = await calculateShortestRoute(source, destination);
      const updatedMetrics = await refreshMetrics();
      const { failedLinks, failedSwitches } =
        getFailureSetsFromMetrics(updatedMetrics);

      setRouteResult(response.data);
      setActivePath(response.data.path);
      applyVisualState(
        response.data.path,
        failedLinks,
        failedSwitches,
        packetAnimationEnabled
      );
      showStatus(
        `Shortest route calculated (Cost: ${response.data.total_cost}, Hops: ${response.data.hops}).`,
        "success"
      );
    } catch (error) {
      console.error("Routing error:", error);

      setActivePath(null);
      const updatedMetrics = await refreshMetrics();
      const { failedLinks, failedSwitches } =
        getFailureSetsFromMetrics(updatedMetrics);
      applyVisualState(null, failedLinks, failedSwitches, packetAnimationEnabled);

      const message =
        error.response?.data?.error ||
        "Unable to calculate route. Check backend connection.";

      setRouteResult({ error: message });
      showStatus(message, "error");
    }
  };

  // Calculate multiple alternative routes
  const calculateMultipleRoutes = async () => {
    if (!source || !destination) {
      alert("Please select both source and destination nodes!");
      return;
    }

    if (source === destination) {
      alert("Source and destination cannot be the same!");
      return;
    }

    try {
      await ensureTopologySynced();
      const response = await calculateAlternativeRoutes(source, destination);

      setAvailableRoutes(response.data.routes);
      showStatus(
        `Found ${response.data.routes.length} available route(s).`,
        "info"
      );
    } catch (error) {
      console.error("Alternative routing error:", error);

      setAvailableRoutes([]);

      const message =
        error.response?.data?.error ||
        "Unable to calculate alternative routes.";
      showStatus(message, "error");
      alert(message);
    }
  };

  // Connect nodes with custom link weight
  const onConnect = useCallback(
    (connection) => {
      const input = prompt("Enter link cost (positive number):", "1");

      if (input === null) return;

      const weight = Number(input);

      if (!Number.isFinite(weight) || weight <= 0) {
        alert("Please enter a valid positive number!");
        return;
      }

      setEdges((eds) =>
        addEdge(
          {
            ...connection,
            type: "packetEdge",
            style: buildEdgeStyle(false, false),
            data: {
              weight,
              status: "up",
              isOnRoute: false,
              animatePacket: false,
              hopIndex: 0,
              reverseDirection: false,
            },
          },
          eds
        )
      );
      setTopologyDirty(true);
      setRouteResult(null);
      setAvailableRoutes([]);
      setActivePath(null);
    },
    [setEdges]
  );

  // Edit an existing link's cost
  const editLinkWeight = (edgeId) => {
    const edge = edges.find((item) => item.id === edgeId);

    if (!edge) return;

    const input = prompt(
      "Enter new link cost:",
      String(edge.data?.weight || 1)
    );

    if (input === null) return;

    const weight = Number(input);

    if (!Number.isFinite(weight) || weight <= 0) {
      alert("Please enter a valid positive number!");
      return;
    }

    setEdges((currentEdges) =>
      currentEdges.map((item) =>
        item.id === edgeId
          ? {
              ...item,
              data: { ...item.data, weight },
            }
          : item
      )
    );
    setTopologyDirty(true);
    setRouteResult(null);
    setAvailableRoutes([]);
    setActivePath(null);
    showStatus("Link cost updated. Click Save Topology or Calculate Route to sync.", "info");
  };

  // Add network nodes with collision-aware placement
  const addNetworkNode = (type) => {
    if (nodes.length >= 40) {
      alert("Maximum limit of 40 network nodes reached!");
      return;
    }

    const labels = {
      host: "Host",
      server: "Server",
      switch: "Switch",
      router: "Router",
      firewall: "Firewall",
    };

    const count = nodeCounters[type]++;
    const id = `${type}-${count}`;
    const baseLabel = `${labels[type]} ${count}`;

    setNodes((currentNodes) => {
      if (currentNodes.length >= 40) {
        return currentNodes;
      }

      const position = findNextAvailablePosition(currentNodes);

      const newNode = {
        id,
        type: "deviceNode",
        position,
        draggable: true,
        data: {
          label: baseLabel,
          baseLabel,
          nodeType: type,
          status: "up",
        },
      };

      return [...currentNodes, newNode];
    });
    setSelectedNodeId(id);
    setTopologyDirty(true);
  };

  // Save topology
  const saveTopology = async () => {
    const hasFailures =
      (metrics?.topology_summary?.failed_link_count ?? 0) > 0 ||
      (metrics?.topology_summary?.failed_switch_count ?? 0) > 0;

    if (hasFailures) {
      const confirmed = window.confirm(
        "Saving replaces the backend topology and resets all simulated link/switch failures and event history. Continue?"
      );
      if (!confirmed) return;
    }

    try {
      const response = await syncTopology();
      setRouteResult(null);
      setAvailableRoutes([]);
      showStatus(response.data.message, "success");
    } catch (error) {
      console.error("Error saving topology:", error);
      const message =
        error.response?.data?.error ||
        "Could not save topology. Check backend connection.";
      showStatus(message, "error");
      alert(message);
    }
  };

  // Clear topology
  const clearTopology = async () => {
    setIsClearing(true);

    try {
      await apiClearTopology();
    } catch (error) {
      console.error("Error clearing topology:", error);
      const message =
        error.response?.data?.error ||
        "Could not clear topology from the backend.";
      showStatus(message, "error");
      alert(message);
      return;
    } finally {
      setIsClearing(false);
    }

    setNodes([]);
    setEdges([]);

    setSource("");
    setDestination("");
    setSelectedLinkKey("");
    setSelectedSwitchId("");
    setSelectedNodeId("");

    setRouteResult(null);
    setAvailableRoutes([]);
    setActivePath(null);
    setInstalledLiveRoute(null);
    setLivePingResult(null);
    setTopologyDirty(false);
    await Promise.all([refreshMetrics(), refreshLiveStatus()]);
    showStatus("Topology and simulation state cleared.", "info");

    nodeCounters = {
      host: 1,
      server: 1,
      switch: 1,
      router: 1,
      firewall: 1,
    };
  };

  const applySimulationResponse = async (data, fallbackMessage) => {
    const updatedMetrics = await refreshMetrics();
    const { failedLinks, failedSwitches } =
      getFailureSetsFromMetrics(updatedMetrics);

    let nextPath = activePath;

    if (data.route_lost) {
      nextPath = null;
      setActivePath(null);
      setRouteResult({
        error: "Route lost: no alternative path exists between the selected nodes.",
      });
      setAvailableRoutes([]);
      showStatus(
        `${data.message}. No alternative route exists (route unreachable).`,
        "error"
      );
    } else if (data.rerouted && data.active_route?.path) {
      nextPath = data.active_route.path;
      setActivePath(nextPath);
      setRouteResult({
        source: data.active_route.source,
        destination: data.active_route.destination,
        path: data.active_route.path,
        total_cost: data.active_route.total_cost,
        hops: data.active_route.hops,
      });
      showStatus(
        `Automatically rerouted! New path cost: ${data.active_route.total_cost}, hops: ${data.active_route.hops}.`,
        "warning"
      );
    } else {
      showStatus(data.message || fallbackMessage, "info");
    }

    applyVisualState(nextPath, failedLinks, failedSwitches, packetAnimationEnabled);
  };

  const handleLinkAction = async (action) => {
    const edge = edges.find(
      (item) => makeEdgeKey(item.source, item.target) === selectedLinkKey
    );

    if (!edge) {
      showStatus("Please select a link to fail or restore.", "error");
      return;
    }

    setIsSimulating(true);
    try {
      await ensureTopologySynced();
      const response =
        action === "fail"
          ? await apiFailLink(edge.source, edge.target)
          : await apiRestoreLink(edge.source, edge.target);

      await applySimulationResponse(
        response.data,
        `Link ${action === "fail" ? "failed" : "restored"}.`
      );
    } catch (error) {
      console.error(`Link ${action} error:`, error);
      showStatus(
        error.response?.data?.error || `Failed to ${action} link.`,
        "error"
      );
    } finally {
      setIsSimulating(false);
    }
  };

  const handleSwitchAction = async (action) => {
    if (!selectedSwitchId) {
      showStatus("Please select a switch to fail or restore.", "error");
      return;
    }

    setIsSimulating(true);
    try {
      await ensureTopologySynced();
      const response =
        action === "fail"
          ? await apiFailSwitch(selectedSwitchId)
          : await apiRestoreSwitch(selectedSwitchId);

      await applySimulationResponse(
        response.data,
        `Switch ${action === "fail" ? "failed" : "restored"}.`
      );
    } catch (error) {
      console.error(`Switch ${action} error:`, error);
      showStatus(
        error.response?.data?.error || `Failed to ${action} switch.`,
        "error"
      );
    } finally {
      setIsSimulating(false);
    }
  };

  const handleStartLiveNetwork = async () => {
    setIsLiveBusy(true);
    setLiveError(null);
    setInstalledLiveRoute(null);
    setLivePingResult(null);
    try {
      await ensureTopologySynced();
      const response = await apiStartLiveNetwork();
      setLiveStatus(response.data);
      showStatus("Live Mininet network started and connected to OS-Ken.", "success");
    } catch (error) {
      const message =
        error.response?.data?.error || "Failed to start live Mininet network.";
      setLiveError(message);
      await refreshLiveStatus();
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleStopLiveNetwork = async () => {
    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const response = await apiStopLiveNetwork();
      setLiveStatus(response.data);
      setInstalledLiveRoute(null);
      setLivePingResult(null);
      showStatus("Live Mininet network stopped (OS-Ken controller remains running).", "info");
    } catch (error) {
      const message =
        error.response?.data?.error || "Failed to stop live Mininet network.";
      setLiveError(message);
      await refreshLiveStatus();
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleVerifyLiveNetwork = async () => {
    setIsLiveBusy(true);
    setLiveError(null);
    setLivePingResult(null);
    try {
      const response = await apiVerifyLiveNetwork();
      const latestStatus = await refreshLiveStatus();
      if (!latestStatus) {
        setLiveStatus((prev) =>
          prev ? { ...prev, last_verify: response.data } : prev
        );
      }
      showStatus(
        response.data.message,
        response.data.passed ? "success" : "error"
      );
    } catch (error) {
      const message =
        error.response?.data?.error || "Live Mininet ping verification failed.";
      setLiveError(message);
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleInstallLiveRoute = async (pathOverride = null) => {
    const targetPath = Array.isArray(pathOverride) ? pathOverride : activePath;
    if (!targetPath || targetPath.length < 3) {
      setLiveError("Calculate or select a route first before applying to live Mininet.");
      return;
    }

    setIsLiveBusy(true);
    setLiveError(null);
    try {
      if (Array.isArray(pathOverride)) {
        highlightRoute(pathOverride);
      }
      const response = await apiInstallLiveRoute(
        targetPath[0],
        targetPath[targetPath.length - 1],
        targetPath
      );
      setInstalledLiveRoute(response.data);
      await Promise.all([refreshMetrics(), refreshLiveStatus()]);
      showStatus(response.data.message, "success");
    } catch (error) {
      const message =
        error.response?.data?.error ||
        "Failed to install OpenFlow 1.3 route on OS-Ken.";
      setLiveError(message);
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handlePingLivePair = async () => {
    if (!source || !destination || source === destination) {
      setLiveError("Select two different hosts as Source and Destination.");
      return;
    }

    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const response = await apiPingLivePair(source, destination, 4);
      setLivePingResult(response.data);
      await refreshAnalytics();
      showStatus(
        response.data.message,
        response.data.passed ? "success" : "error"
      );
    } catch (error) {
      const message =
        error.response?.data?.error || "Real Mininet host-to-host ping failed.";
      setLiveError(message);
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleMeasureThroughput = async () => {
    if (!source || !destination || source === destination) {
      setAnalyticsError("Select two different hosts as Source and Destination.");
      return;
    }

    setIsLiveBusy(true);
    setAnalyticsError(null);
    try {
      const response = await apiMeasureLiveThroughput(source, destination, 3);
      await refreshAnalytics();
      showStatus(response.data.message, "success");
    } catch (error) {
      setAnalyticsError(
        error.response?.data?.error || "Real iperf3 throughput measurement failed."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleResetAnalytics = async () => {
    setIsLiveBusy(true);
    setAnalyticsError(null);
    try {
      await apiResetLiveAnalytics();
      await refreshAnalytics();
      showStatus("Analytics session history reset.", "info");
    } catch (error) {
      setAnalyticsError(
        error.response?.data?.error || "Could not reset analytics session."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const applyLiveFailureResult = async (data, fallbackMessage) => {
    const [updatedMetrics] = await Promise.all([
      refreshMetrics(),
      refreshLiveStatus(),
    ]);
    const { failedLinks, failedSwitches } =
      getFailureSetsFromMetrics(updatedMetrics);

    let nextPath = activePath;
    if (data.route_lost) {
      nextPath = null;
      setActivePath(null);
      setInstalledLiveRoute(null);
      setRouteResult({
        error: "Live route lost: no alternative path available in Mininet.",
      });
      showStatus(`${data.message}. No alternative live route available.`, "error");
    } else if (data.rerouted && data.active_route?.path) {
      nextPath = data.active_route.path;
      setActivePath(nextPath);
      setInstalledLiveRoute({
        status: "installed",
        replaced: true,
        source: data.active_route.source,
        destination: data.active_route.destination,
        src_ip: data.active_route.src_ip,
        dst_ip: data.active_route.dst_ip,
        path: data.active_route.path,
        total_cost: data.active_route.total_cost,
        hops: data.active_route.flow_hops || [],
      });
      setRouteResult({
        source: data.active_route.source,
        destination: data.active_route.destination,
        path: data.active_route.path,
        total_cost: data.active_route.total_cost,
        hops: data.active_route.hops,
      });
      showStatus(
        `Live OpenFlow route auto-rerouted! New path: ${data.active_route.path
          .map((id) => getNodeLabel(id))
          .join(" → ")}`,
        "warning"
      );
    } else {
      showStatus(data.message || fallbackMessage, "info");
    }

    applyVisualState(nextPath, failedLinks, failedSwitches, packetAnimationEnabled);
  };

  const handleFailLiveLink = async (linkSource, linkTarget) => {
    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const res = await apiFailLiveLink(linkSource, linkTarget);
      await applyLiveFailureResult(res.data, "Live link failed.");
    } catch (error) {
      setLiveError(
        error.response?.data?.error || "Failed to bring live Mininet link down."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleRestoreLiveLink = async (linkSource, linkTarget) => {
    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const res = await apiRestoreLiveLink(linkSource, linkTarget);
      await applyLiveFailureResult(res.data, "Live link restored.");
    } catch (error) {
      setLiveError(
        error.response?.data?.error || "Failed to restore live Mininet link."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleFailLiveSwitch = async (switchId) => {
    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const res = await apiFailLiveSwitch(switchId);
      await applyLiveFailureResult(res.data, "Live switch failed.");
    } catch (error) {
      setLiveError(
        error.response?.data?.error || "Failed to fail live OVS switch."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleRestoreLiveSwitch = async (switchId) => {
    setIsLiveBusy(true);
    setLiveError(null);
    try {
      const res = await apiRestoreLiveSwitch(switchId);
      await applyLiveFailureResult(res.data, "Live switch restored.");
    } catch (error) {
      setLiveError(
        error.response?.data?.error || "Failed to restore live OVS switch."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const switchNodes = nodes.filter((node) => getNodeType(node) === "switch");
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) || null;
  const selectedLiveHost = selectedNode
    ? (liveStatus?.hosts || []).find((h) => h.id === selectedNode.id)
    : null;
  const selectedLiveSwitch = selectedNode
    ? (liveStatus?.switches || []).find((s) => s.id === selectedNode.id)
    : null;
  const isBusy = isClearing || isSimulating;

  return (
    <div className="app-container">
      <header className="topbar">
        <div>
          <h1>SDN Routing Simulator</h1>
          <p>
            Interactive Topology Designer, OpenFlow 1.3 Controller &amp; Live
            Mininet Analytics
          </p>
        </div>

        <div className="topbar-badges">
          {topologyDirty && (
            <span className="unsaved-badge">Unsaved Changes</span>
          )}
          <div className="status">
            <span className="status-dot"></span>
            Graph Simulation Ready
          </div>
          <div
            className={`status ${
              liveStatus?.running ? "status-live-on" : "status-live-off"
            }`}
          >
            <span className="status-dot"></span>
            {liveStatus?.running
              ? `Live Mininet (${liveStatus.connected_switches?.length || 0} SW)`
              : liveStatus?.available
              ? "Live Bridge Idle"
              : "Live Bridge Offline"}
          </div>
        </div>
      </header>

      <div className="workspace">
        <aside className="sidebar">
          <h2>Network Devices</h2>

          <p className="sidebar-description">
            Add devices to your topology (max 40)
          </p>

          <button
            className="device-palette-btn"
            disabled={isBusy}
            onClick={() => addNetworkNode("host")}
          >
            <Monitor size={16} />
            <span>+ Add Host / PC</span>
          </button>

          <button
            className="device-palette-btn"
            disabled={isBusy}
            onClick={() => addNetworkNode("server")}
          >
            <Server size={16} />
            <span>+ Add Server</span>
          </button>

          <button
            className="device-palette-btn"
            disabled={isBusy}
            onClick={() => addNetworkNode("switch")}
          >
            <Network size={16} />
            <span>+ Add Switch</span>
          </button>

          <button
            className="device-palette-btn"
            disabled={isBusy}
            onClick={() => addNetworkNode("router")}
            title="Supported in Graph Simulation mode (not live Mininet)"
          >
            <Router size={16} />
            <span>+ Add Router</span>
          </button>

          <button
            className="device-palette-btn"
            disabled={isBusy}
            onClick={() => addNetworkNode("firewall")}
            title="Supported in Graph Simulation mode (not live Mininet)"
          >
            <Shield size={16} />
            <span>+ Add Firewall</span>
          </button>

          <p className="sidebar-hint">
            Hosts, Servers &amp; Switches deploy to live Mininet. Routers &amp;
            Firewalls run in Graph Simulation only.
          </p>

          <div className="divider"></div>

          <h3>Topology Summary</h3>

          <div className="info-card">
            <span>Devices</span>
            <strong>{nodes.length} / 40</strong>
          </div>

          <div className="info-card">
            <span>Connections</span>
            <strong>{edges.length}</strong>
          </div>

          <button disabled={isBusy} onClick={saveTopology}>
            Save Topology
          </button>

          <button
            className="clear-button"
            disabled={isBusy}
            onClick={clearTopology}
          >
            Clear Topology
          </button>

          {selectedNode && (
            <>
              <div className="divider"></div>
              <div className="device-inspector">
                <h3>Selected Device</h3>
                <div className="inspector-row">
                  <span>Label</span>
                  <strong>{getNodeBaseLabel(selectedNode)}</strong>
                </div>
                <div className="inspector-row">
                  <span>ID / Type</span>
                  <code>
                    {selectedNode.id} ({getNodeType(selectedNode)})
                  </code>
                </div>
                <div className="inspector-row">
                  <span>Status</span>
                  <strong
                    className={
                      selectedNode.data?.status === "down"
                        ? "value-danger"
                        : "status-active"
                    }
                  >
                    {(selectedNode.data?.status || "up").toUpperCase()}
                  </strong>
                </div>
                {selectedLiveHost && (
                  <>
                    <div className="inspector-row">
                      <span>Live IP</span>
                      <code>{selectedLiveHost.ip}</code>
                    </div>
                    <div className="inspector-row">
                      <span>Attachment</span>
                      <code>
                        {selectedLiveHost.switch_mn_name
                          ? `${selectedLiveHost.switch_mn_name}:p${selectedLiveHost.switch_port}`
                          : "unlinked"}
                      </code>
                    </div>
                  </>
                )}
                {selectedLiveSwitch && (
                  <div className="inspector-row">
                    <span>OVS DPID</span>
                    <code>
                      {selectedLiveSwitch.mn_name} ({selectedLiveSwitch.dpid.slice(-4)})
                    </code>
                  </div>
                )}
              </div>
            </>
          )}
        </aside>

        <main className="canvas-section">
          <div className="routing-panel">
            <h3>Shortest Path Routing</h3>

            <div className="routing-controls">
              <div className="routing-field">
                <label htmlFor="route-source">Source Node</label>
                <select
                  id="route-source"
                  value={source}
                  onChange={(e) => {
                    setSource(e.target.value);
                    setRouteResult(null);
                    setAvailableRoutes([]);
                  }}
                >
                  <option value="">Select Source</option>

                  {nodes.map((node) => (
                    <option key={node.id} value={node.id}>
                      {getNodeBaseLabel(node)}
                      {node.data?.status === "down" ? " (DOWN)" : ""}
                    </option>
                  ))}
                </select>
              </div>

              <div className="routing-field">
                <label htmlFor="route-destination">Destination Node</label>
                <select
                  id="route-destination"
                  value={destination}
                  onChange={(e) => {
                    setDestination(e.target.value);
                    setRouteResult(null);
                    setAvailableRoutes([]);
                  }}
                >
                  <option value="">Select Destination</option>

                  {nodes.map((node) => (
                    <option key={node.id} value={node.id}>
                      {getNodeBaseLabel(node)}
                      {node.data?.status === "down" ? " (DOWN)" : ""}
                    </option>
                  ))}
                </select>
              </div>

              <div className="routing-actions">
                <button disabled={isBusy} onClick={calculateRoute}>
                  Calculate Shortest Route
                </button>

                <button disabled={isBusy} onClick={calculateMultipleRoutes}>
                  Find Alternative Routes
                </button>

                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => setPacketAnimationEnabled((prev) => !prev)}
                >
                  {packetAnimationEnabled
                    ? "Pause Packet Animation"
                    : "Start Packet Animation"}
                </button>
              </div>
            </div>

            <p className="animation-note">
              Packet animation is a visual simulation along the computed route,
              not actual network packet transmission.
            </p>

            {statusMessage && (
              <div className={`status-banner banner-${statusMessage.tone}`}>
                {statusMessage.text}
              </div>
            )}

            {/* Shortest route result */}
            {routeResult && (
              <div
                className={`route-result ${
                  routeResult.error ? "route-result-error" : ""
                }`}
              >
                {routeResult.error ? (
                  <p>{routeResult.error}</p>
                ) : (
                  <>
                    <h4>Shortest Route</h4>

                    <p>
                      <strong>Path:</strong>{" "}
                      {routeResult.path
                        .map((id) => getNodeLabel(id))
                        .join(" → ")}
                    </p>

                    <p>
                      <strong>Total Cost:</strong> {routeResult.total_cost}
                    </p>

                    <p>
                      <strong>Hops:</strong> {routeResult.hops}
                    </p>

                    {liveStatus?.running && (
                      <button
                        type="button"
                        disabled={isLiveBusy}
                        onClick={() => handleInstallLiveRoute(routeResult.path)}
                      >
                        Apply Route to Live Mininet
                      </button>
                    )}
                  </>
                )}
              </div>
            )}

            {/* Alternative routes result */}
            {availableRoutes.length > 0 && (
              <div className="route-result">
                <h4>Available Alternative Routes</h4>

                {availableRoutes.map((route, index) => (
                  <div key={index}>
                    <p>
                      <strong>Route {index + 1}:</strong>{" "}
                      {route.path.map((id) => getNodeLabel(id)).join(" → ")}
                    </p>

                    <p>
                      <strong>Total Cost:</strong> {route.total_cost}
                    </p>

                    <p>
                      <strong>Hops:</strong> {route.hops}
                    </p>
                    <button onClick={() => highlightRoute(route.path)}>
                      Highlight This Route
                    </button>
                    {liveStatus?.running && (
                      <button
                        type="button"
                        style={{ marginLeft: "8px" }}
                        disabled={isLiveBusy}
                        onClick={() => handleInstallLiveRoute(route.path)}
                      >
                        Apply to Live Mininet
                      </button>
                    )}

                    <hr />
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="simulation-panel">
            <h3>Failure &amp; Recovery Simulation</h3>

            <div className="simulation-controls">
              <div className="control-group">
                <label>Link</label>
                <select
                  value={selectedLinkKey}
                  onChange={(e) => setSelectedLinkKey(e.target.value)}
                >
                  <option value="">Select Link</option>
                  {edges.map((edge) => {
                    const key = makeEdgeKey(edge.source, edge.target);
                    const statusLabel =
                      edge.data?.status === "down" ? "DOWN" : "UP";
                    return (
                      <option key={key} value={key}>
                        {getNodeLabel(edge.source)} ↔ {getNodeLabel(edge.target)}{" "}
                        (Cost: {edge.data?.weight ?? 1}) [{statusLabel}]
                      </option>
                    );
                  })}
                </select>
                <button
                  type="button"
                  className="danger-button"
                  disabled={isBusy || !selectedLinkKey}
                  onClick={() => handleLinkAction("fail")}
                >
                  Fail Link
                </button>
                <button
                  type="button"
                  className="restore-button"
                  disabled={isBusy || !selectedLinkKey}
                  onClick={() => handleLinkAction("restore")}
                >
                  Restore Link
                </button>
              </div>

              <div className="control-group">
                <label>Switch</label>
                <select
                  value={selectedSwitchId}
                  onChange={(e) => setSelectedSwitchId(e.target.value)}
                >
                  <option value="">Select Switch</option>
                  {switchNodes.map((node) => {
                    const statusLabel =
                      node.data?.status === "down" ? "DOWN" : "UP";
                    return (
                      <option key={node.id} value={node.id}>
                        {getNodeBaseLabel(node)} [{statusLabel}]
                      </option>
                    );
                  })}
                </select>
                <button
                  type="button"
                  className="danger-button"
                  disabled={isBusy || !selectedSwitchId}
                  onClick={() => handleSwitchAction("fail")}
                >
                  Fail Switch
                </button>
                <button
                  type="button"
                  className="restore-button"
                  disabled={isBusy || !selectedSwitchId}
                  onClick={() => handleSwitchAction("restore")}
                >
                  Restore Switch
                </button>
              </div>
            </div>
          </div>

          <div className="canvas-header">
            <div>
              <h2>Network Canvas</h2>
              <p>
                Add devices, connect them by dragging between handles, and
                double-click any link to edit its cost.
              </p>
            </div>
          </div>

          <div
            className="flow-container"
            style={{ pointerEvents: isClearing ? "none" : "auto" }}
          >
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              edgeTypes={EDGE_TYPES}
              onNodeClick={(_, node) => setSelectedNodeId(node.id)}
              onPaneClick={() => setSelectedNodeId("")}
              onEdgeDoubleClick={(_, edge) => editLinkWeight(edge.id)}
              defaultEdgeOptions={{
                type: "packetEdge",
              }}
              onNodesChange={handleNodesChange}
              onEdgesChange={handleEdgesChange}
              onConnect={onConnect}
              nodesDraggable={true}
              nodesConnectable={true}
              elementsSelectable={true}
              selectionOnDrag={false}
              deleteKeyCode="Backspace"
              fitView
              fitViewOptions={{ padding: 0.2 }}
            >
              <Background color="#334155" gap={22} />
              <Controls />
              <MiniMap />
            </ReactFlow>
          </div>

          <div className="dashboard-tabs" role="tablist" aria-label="Dashboard Sections">
            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "live"}
              className={`dashboard-tab ${
                activeBottomTab === "live" ? "dashboard-tab-active" : ""
              }`}
              onClick={() => setActiveBottomTab("live")}
            >
              Live Mininet &amp; OS-Ken
              <span className="tab-pill">
                {liveStatus?.running ? "LIVE" : "IDLE"}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "analytics"}
              className={`dashboard-tab ${
                activeBottomTab === "analytics" ? "dashboard-tab-active" : ""
              }`}
              onClick={() => setActiveBottomTab("analytics")}
            >
              Real-Time Analytics
              <span className="tab-pill">
                {(liveAnalytics?.latency_samples?.length || 0) +
                  (liveAnalytics?.throughput_samples?.length || 0)}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "simulation"}
              className={`dashboard-tab ${
                activeBottomTab === "simulation" ? "dashboard-tab-active" : ""
              }`}
              onClick={() => setActiveBottomTab("simulation")}
            >
              Graph Simulation Metrics
              <span className="tab-pill tab-pill-sim">SIMULATED</span>
            </button>
          </div>

          {activeBottomTab === "live" && (
            <LiveMininetPanel
              liveStatus={liveStatus}
              liveMetrics={liveMetrics}
              isLiveBusy={isLiveBusy}
              liveError={liveError}
              hasNodes={nodes.length > 0}
              selectedSource={source}
              selectedDestination={destination}
              activePath={activePath}
              installedLiveRoute={installedLiveRoute}
              livePingResult={livePingResult}
              getNodeLabel={getNodeLabel}
              onRefreshStatus={refreshLiveStatus}
              onStartLive={handleStartLiveNetwork}
              onStopLive={handleStopLiveNetwork}
              onVerifyLive={handleVerifyLiveNetwork}
              onInstallActiveRoute={() => handleInstallLiveRoute(null)}
              onPingPair={handlePingLivePair}
              onFailLiveLink={handleFailLiveLink}
              onRestoreLiveLink={handleRestoreLiveLink}
              onFailLiveSwitch={handleFailLiveSwitch}
              onRestoreLiveSwitch={handleRestoreLiveSwitch}
            />
          )}

          {activeBottomTab === "analytics" && (
            <AnalyticsDashboard
              analytics={liveAnalytics}
              telemetry={liveTelemetry}
              isLiveRunning={Boolean(liveStatus?.running)}
              isBusy={isLiveBusy}
              autoRefresh={analyticsAutoRefresh}
              selectedSource={source}
              selectedDestination={destination}
              analyticsError={analyticsError}
              onToggleAutoRefresh={() => setAnalyticsAutoRefresh((prev) => !prev)}
              onRefresh={refreshAnalytics}
              onMeasureThroughput={handleMeasureThroughput}
              onResetSession={handleResetAnalytics}
            />
          )}

          {activeBottomTab === "simulation" && (
            <MetricsDashboard
              metrics={metrics}
              getNodeLabel={getNodeLabel}
              onRefresh={refreshMetrics}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
