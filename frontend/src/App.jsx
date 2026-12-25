import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  GitCommitHorizontal,
  LayoutGrid,
  Maximize2,
  MousePointer,
  Redo2,
  Save,
  Trash2,
  Undo2,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";

import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  MiniMap,
  addEdge,
  useNodesState,
  useEdgesState,
  useReactFlow,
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
import NodeContextMenu from "./components/NodeContextMenu";
import TopNavBar from "./components/TopNavBar";
import LeftPalette from "./components/LeftPalette";
import RightInspector from "./components/RightInspector";
import MetricsDashboard from "./components/MetricsDashboard";
import LiveMininetPanel from "./components/LiveMininetPanel";
import AnalyticsDashboard from "./components/AnalyticsDashboard";
import { autoArrangeNodes, findNextAvailablePosition } from "./utils/layout";

const NODE_TYPES = {
  deviceNode: DeviceNode,
};

const EDGE_TYPES = {
  packetEdge: PacketEdge,
};

const DEVICE_LABELS = {
  host: "Host",
  server: "Server",
  switch: "Switch",
  router: "Router",
  firewall: "Firewall",
};

const MAX_HISTORY = 40;

let nodeCounters = {
  host: 1,
  server: 1,
  switch: 1,
  router: 1,
  firewall: 1,
};

const makeEdgeKey = (a, b) => [a, b].sort().join("::");

const getNodeType = (node) => node.data?.nodeType || node.id.split("-")[0];

const getNodeBaseLabel = (node) =>
  node.data?.baseLabel || node.data?.label || node.id;

const getChangeList = (changes) => {
  if (Array.isArray(changes)) return changes;
  if (changes && typeof changes.toArray === "function") {
    return changes.toArray();
  }
  return [];
};

const buildEdgeStyle = (isDown, isOnRoute) => {
  if (isDown) {
    return {
      stroke: "#ef4444",
      strokeWidth: 2.5,
      strokeDasharray: "6 4",
      opacity: 0.9,
    };
  }

  if (isOnRoute) {
    return {
      stroke: "#3b82f6",
      strokeWidth: 3.5,
      opacity: 1,
    };
  }

  return {
    stroke: "#38bdf8",
    strokeWidth: 1.75,
    opacity: 0.55,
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

const cloneGraphSnapshot = (nodes, edges) => ({
  nodes: nodes.map((n) => ({
    ...n,
    position: { ...n.position },
    data: { ...n.data },
  })),
  edges: edges.map((e) => ({
    ...e,
    style: e.style ? { ...e.style } : undefined,
    data: { ...e.data },
  })),
});

function SimulatorWorkspace() {
  const { zoomIn, zoomOut, fitView, screenToFlowPosition } = useReactFlow();
  const canvasWrapperRef = useRef(null);

  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  const [historyPast, setHistoryPast] = useState([]);
  const [historyFuture, setHistoryFuture] = useState([]);

  const [topologyName, setTopologyName] = useState("sdn-campus-fabric");
  const [activeView, setActiveView] = useState("designer");
  const [activeTool, setActiveTool] = useState("select");

  const [leftCollapsed, setLeftCollapsed] = useState(false);
  const [rightCollapsed, setRightCollapsed] = useState(false);
  const [bottomExpanded, setBottomExpanded] = useState(true);
  const [activeBottomTab, setActiveBottomTab] = useState("live");
  const [settingsOpen, setSettingsOpen] = useState(false);

  const [source, setSource] = useState("");
  const [destination, setDestination] = useState("");
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const [selectedLinkKey, setSelectedLinkKey] = useState("");
  const [selectedSwitchId, setSelectedSwitchId] = useState("");
  const [contextMenu, setContextMenu] = useState(null);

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

  const showStatus = useCallback((text, tone = "info") => {
    setStatusMessage({ text, tone });
  }, []);

  const pushHistorySnapshot = useCallback(
    (snapNodes, snapEdges) => {
      const snap = cloneGraphSnapshot(snapNodes, snapEdges);
      setHistoryPast((prev) => [...prev.slice(-(MAX_HISTORY - 1)), snap]);
      setHistoryFuture([]);
    },
    []
  );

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

  useEffect(() => {
    let active = true;

    apiGetMetrics()
      .then((response) => {
        if (active) setMetrics(response.data);
      })
      .catch((error) => {
        console.error("Failed to fetch initial metrics:", error);
      });

    apiGetLiveStatus()
      .then((response) => {
        if (active) setLiveStatus(response.data);
      })
      .catch((error) => {
        if (active) setLiveStatus(error.response?.data || null);
      });

    return () => {
      active = false;
    };
  }, []);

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
        .catch(() => {});
    }, 3000);

    return () => clearInterval(intervalId);
  }, [analyticsAutoRefresh, liveStatus?.running]);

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

  const highlightRoute = useCallback(
    (path) => {
      setActivePath(path);
      const { failedLinks, failedSwitches } = getFailureSetsFromMetrics(metrics);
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
    await Promise.all([refreshMetrics(), refreshLiveStatus()]);
    return response;
  };

  const ensureTopologySynced = async () => {
    if (!topologyDirty) return;

    const hasFailures =
      (metrics?.topology_summary?.failed_link_count ?? 0) > 0 ||
      (metrics?.topology_summary?.failed_switch_count ?? 0) > 0;

    if (hasFailures) {
      showStatus(
        "Topology changes saved to backend, resetting prior simulated failures.",
        "warning"
      );
    }

    await syncTopology();
  };

  const clearRouteSelectionState = useCallback(() => {
    setRouteResult(null);
    setAvailableRoutes([]);
    setActivePath(null);
  }, []);

  const deleteDeviceById = useCallback(
    (nodeId) => {
      if (!nodeId) return;
      pushHistorySnapshot(nodes, edges);

      setNodes((curr) => curr.filter((n) => n.id !== nodeId));
      setEdges((curr) =>
        curr.filter((e) => e.source !== nodeId && e.target !== nodeId)
      );

      if (selectedNodeId === nodeId) setSelectedNodeId("");
      if (source === nodeId) setSource("");
      if (destination === nodeId) setDestination("");
      if (selectedSwitchId === nodeId) setSelectedSwitchId("");

      setContextMenu(null);
      setTopologyDirty(true);
      clearRouteSelectionState();
      showStatus(`Removed device '${nodeId}' and its connected links.`, "info");
    },
    [
      clearRouteSelectionState,
      destination,
      edges,
      nodes,
      pushHistorySnapshot,
      selectedNodeId,
      selectedSwitchId,
      setEdges,
      setNodes,
      showStatus,
      source,
    ]
  );

  const deleteEdgeById = useCallback(
    (edgeId) => {
      if (!edgeId) return;
      pushHistorySnapshot(nodes, edges);
      setEdges((curr) => curr.filter((e) => e.id !== edgeId));
      setTopologyDirty(true);
      clearRouteSelectionState();
      showStatus("Removed network link.", "info");
    },
    [clearRouteSelectionState, edges, nodes, pushHistorySnapshot, setEdges, showStatus]
  );

  const renameDeviceById = useCallback(
    (nodeId) => {
      const target = nodes.find((n) => n.id === nodeId);
      if (!target) return;

      const currentLabel = getNodeBaseLabel(target);
      const nextLabel = window.prompt("Enter new device name:", currentLabel);
      if (nextLabel === null) return;

      const trimmed = nextLabel.trim();
      if (!trimmed) {
        alert("Device name cannot be empty.");
        return;
      }

      pushHistorySnapshot(nodes, edges);
      setNodes((curr) =>
        curr.map((n) =>
          n.id === nodeId
            ? {
                ...n,
                data: {
                  ...n.data,
                  baseLabel: trimmed,
                  label:
                    n.data?.status === "down" ? `${trimmed} (DOWN)` : trimmed,
                },
              }
            : n
        )
      );
      setTopologyDirty(true);
      showStatus(`Renamed '${currentLabel}' to '${trimmed}'.`, "info");
    },
    [edges, nodes, pushHistorySnapshot, setNodes, showStatus]
  );

  const duplicateDeviceById = useCallback(
    (nodeId) => {
      const target = nodes.find((n) => n.id === nodeId);
      if (!target) return;
      if (nodes.length >= 40) {
        alert("Maximum limit of 40 network nodes reached!");
        return;
      }

      const type = getNodeType(target);
      const count = nodeCounters[type]++;
      const newId = `${type}-${count}`;
      const baseLabel = `${DEVICE_LABELS[type] || "Device"} ${count}`;

      pushHistorySnapshot(nodes, edges);
      const candidate = {
        x: (target.position?.x ?? 100) + 45,
        y: (target.position?.y ?? 100) + 45,
      };

      const newNode = {
        id: newId,
        type: "deviceNode",
        position: candidate,
        draggable: true,
        data: {
          label: baseLabel,
          baseLabel,
          nodeType: type,
          status: "up",
        },
      };

      setNodes((curr) => [...curr, newNode]);
      setSelectedNodeId(newId);
      setTopologyDirty(true);
      showStatus(`Duplicated device as '${baseLabel}'.`, "info");
    },
    [edges, nodes, pushHistorySnapshot, setNodes, showStatus]
  );

  const handleUndo = useCallback(() => {
    if (historyPast.length === 0) return;
    const previous = historyPast[historyPast.length - 1];
    const currentSnap = cloneGraphSnapshot(nodes, edges);

    setHistoryPast((prev) => prev.slice(0, -1));
    setHistoryFuture((prev) => [currentSnap, ...prev.slice(0, MAX_HISTORY - 1)]);

    setNodes(previous.nodes);
    setEdges(previous.edges);
    setTopologyDirty(true);
    clearRouteSelectionState();
    setSelectedNodeId("");
    setContextMenu(null);
    showStatus(
      "Undid last topology edit. Save or Calculate Route to sync backend.",
      "info"
    );
  }, [
    clearRouteSelectionState,
    edges,
    historyPast,
    nodes,
    setEdges,
    setNodes,
    showStatus,
  ]);

  const handleRedo = useCallback(() => {
    if (historyFuture.length === 0) return;
    const nextSnap = historyFuture[0];
    const currentSnap = cloneGraphSnapshot(nodes, edges);

    setHistoryFuture((prev) => prev.slice(1));
    setHistoryPast((prev) => [...prev.slice(-(MAX_HISTORY - 1)), currentSnap]);

    setNodes(nextSnap.nodes);
    setEdges(nextSnap.edges);
    setTopologyDirty(true);
    clearRouteSelectionState();
    setSelectedNodeId("");
    setContextMenu(null);
    showStatus("Redid topology edit.", "info");
  }, [
    clearRouteSelectionState,
    edges,
    historyFuture,
    nodes,
    setEdges,
    setNodes,
    showStatus,
  ]);

  // Global keyboard shortcuts (guarded against typing in inputs/selects)
  useEffect(() => {
    const onKeyDown = (event) => {
      const tag = event.target?.tagName?.toLowerCase();
      if (
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        event.target?.isContentEditable
      ) {
        return;
      }

      const mod = event.ctrlKey || event.metaKey;
      if (mod && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) {
          handleRedo();
        } else {
          handleUndo();
        }
        return;
      }
      if (mod && event.key.toLowerCase() === "y") {
        event.preventDefault();
        handleRedo();
        return;
      }

      if (event.key === "Escape") {
        setContextMenu(null);
        setActiveTool("select");
        return;
      }

      if (!mod) {
        const lower = event.key.toLowerCase();
        if (lower === "v") setActiveTool("select");
        if (lower === "c") setActiveTool("connect");
        if (lower === "x") setActiveTool("delete");
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleRedo, handleUndo]);

  const handleNodesChange = useCallback(
    (changes) => {
      const list = getChangeList(changes);
      const removedIds = list
        .filter((change) => change.type === "remove")
        .map((change) => change.id);

      if (removedIds.length > 0) {
        pushHistorySnapshot(nodes, edges);
        setTopologyDirty(true);
        clearRouteSelectionState();
        if (removedIds.includes(source)) setSource("");
        if (removedIds.includes(destination)) setDestination("");
        if (removedIds.includes(selectedSwitchId)) setSelectedSwitchId("");
        if (removedIds.includes(selectedNodeId)) setSelectedNodeId("");
      }

      onNodesChange(changes);
    },
    [
      clearRouteSelectionState,
      destination,
      edges,
      nodes,
      onNodesChange,
      pushHistorySnapshot,
      selectedNodeId,
      selectedSwitchId,
      source,
    ]
  );

  const handleEdgesChange = useCallback(
    (changes) => {
      const list = getChangeList(changes);
      const hasRemoval = list.some((change) => change.type === "remove");

      if (hasRemoval) {
        pushHistorySnapshot(nodes, edges);
        setTopologyDirty(true);
        clearRouteSelectionState();
      }

      onEdgesChange(changes);
    },
    [clearRouteSelectionState, edges, nodes, onEdgesChange, pushHistorySnapshot]
  );

  const calculateRoute = async () => {
    if (!source || !destination) {
      alert("Please select both source and destination devices!");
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

  const calculateMultipleRoutes = async () => {
    if (!source || !destination) {
      alert("Please select both source and destination devices!");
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

  const onConnect = useCallback(
    (connection) => {
      if (connection.source === connection.target) return;
      const alreadyExists = edges.some(
        (e) =>
          (e.source === connection.source && e.target === connection.target) ||
          (e.source === connection.target && e.target === connection.source)
      );
      if (alreadyExists) {
        showStatus("A link already exists between these two devices.", "warning");
        return;
      }

      const input = prompt("Enter link cost (positive number):", "1");
      if (input === null) return;

      const weight = Number(input);
      if (!Number.isFinite(weight) || weight <= 0) {
        alert("Please enter a valid positive number!");
        return;
      }

      pushHistorySnapshot(nodes, edges);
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
      clearRouteSelectionState();
    },
    [clearRouteSelectionState, edges, nodes, pushHistorySnapshot, setEdges, showStatus]
  );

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

    pushHistorySnapshot(nodes, edges);
    setEdges((currentEdges) =>
      currentEdges.map((item) =>
        item.id === edgeId
          ? { ...item, data: { ...item.data, weight } }
          : item
      )
    );
    setTopologyDirty(true);
    clearRouteSelectionState();
    showStatus("Link cost updated. Save or Calculate Route to sync.", "info");
  };

  const addNetworkNode = useCallback(
    (type, customPosition = null) => {
      if (nodes.length >= 40) {
        alert("Maximum limit of 40 network nodes reached!");
        return;
      }

      const count = nodeCounters[type]++;
      const id = `${type}-${count}`;
      const baseLabel = `${DEVICE_LABELS[type] || "Device"} ${count}`;

      pushHistorySnapshot(nodes, edges);

      setNodes((currentNodes) => {
        if (currentNodes.length >= 40) return currentNodes;
        const position = customPosition || findNextAvailablePosition(currentNodes);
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
    },
    [edges, nodes, pushHistorySnapshot, setNodes]
  );

  const handleCanvasDragOver = useCallback((event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  }, []);

  const handleCanvasDrop = useCallback(
    (event) => {
      event.preventDefault();
      const deviceType = event.dataTransfer.getData("application/sdn-device-type");
      if (!deviceType || !DEVICE_LABELS[deviceType]) return;

      const position = screenToFlowPosition({
        x: event.clientX,
        y: event.clientY,
      });
      addNetworkNode(deviceType, {
        x: Math.round(position.x - 45),
        y: Math.round(position.y - 45),
      });
    },
    [addNetworkNode, screenToFlowPosition]
  );

  const handleAutoArrange = () => {
    if (nodes.length === 0) return;
    pushHistorySnapshot(nodes, edges);
    setNodes((curr) => autoArrangeNodes(curr, edges));
    setTimeout(() => fitView({ padding: 0.32, duration: 250 }), 40);
    showStatus("Topology auto-arranged cleanly without changing links or weights.", "info");
  };

  const saveTopology = async () => {
    const hasFailures =
      (metrics?.topology_summary?.failed_link_count ?? 0) > 0 ||
      (metrics?.topology_summary?.failed_switch_count ?? 0) > 0;

    if (hasFailures) {
      const confirmed = window.confirm(
        "Saving replaces the backend topology and resets simulated failures and event history. Continue?"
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

  const clearTopology = async () => {
    if (nodes.length > 0 || edges.length > 0) {
      const confirmed = window.confirm(
        "Clear all devices and connections from the workspace?"
      );
      if (!confirmed) return;
    }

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
    setHistoryPast([]);
    setHistoryFuture([]);
    setSource("");
    setDestination("");
    setSelectedLinkKey("");
    setSelectedSwitchId("");
    setSelectedNodeId("");
    setContextMenu(null);
    clearRouteSelectionState();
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
        error: "Route lost: no alternative path exists between selected devices.",
      });
      setAvailableRoutes([]);
      showStatus(`${data.message}. Route unreachable.`, "error");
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
        `Auto-rerouted! New cost: ${data.active_route.total_cost}, hops: ${data.active_route.hops}.`,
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
      await refreshAnalytics();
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
      await refreshAnalytics();
      showStatus("Live Mininet stopped (OS-Ken remains running).", "info");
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
      await refreshLiveStatus();
      showStatus(
        response.data.message,
        response.data.passed ? "success" : "error"
      );
    } catch (error) {
      setLiveError(
        error.response?.data?.error || "Live Mininet ping verification failed."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleInstallLiveRoute = async (pathOverride = null) => {
    const targetPath = Array.isArray(pathOverride) ? pathOverride : activePath;
    if (!targetPath || targetPath.length < 3) {
      setLiveError("Calculate or select a route first.");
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
      setLiveError(
        error.response?.data?.error ||
          "Failed to install OpenFlow 1.3 route on OS-Ken."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handlePingLivePair = async () => {
    if (!source || !destination || source === destination) {
      setLiveError("Select two different host/server devices.");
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
      setLiveError(
        error.response?.data?.error || "Real Mininet host-to-host ping failed."
      );
    } finally {
      setIsLiveBusy(false);
    }
  };

  const handleMeasureThroughput = async () => {
    if (!source || !destination || source === destination) {
      setAnalyticsError("Select two different host/server devices.");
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
        error.response?.data?.error || "Real iperf3 throughput test failed."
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

  const handleNavigateView = (view) => {
    setActiveView(view);
    if (view === "analytics") {
      setBottomExpanded(true);
      setActiveBottomTab("analytics");
      refreshAnalytics();
    }
  };

  const handleNodeClick = (_, node) => {
    setContextMenu(null);
    if (activeTool === "delete") {
      deleteDeviceById(node.id);
      return;
    }
    setSelectedNodeId(node.id);
  };

  const handleEdgeClick = (_, edge) => {
    setContextMenu(null);
    if (activeTool === "delete") {
      deleteEdgeById(edge.id);
    }
  };

  const handleNodeContextMenu = (event, node) => {
    event.preventDefault();
    setSelectedNodeId(node.id);
    setContextMenu({
      nodeId: node.id,
      label: getNodeBaseLabel(node),
      x: Math.min(event.clientX, window.innerWidth - 190),
      y: Math.min(event.clientY, window.innerHeight - 180),
    });
  };

  const selectedNode = nodes.find((node) => node.id === selectedNodeId) || null;
  const isBusy = isClearing || isSimulating;

  return (
    <div className="soc-app">
      <TopNavBar
        topologyName={topologyName}
        onChangeTopologyName={setTopologyName}
        topologyDirty={topologyDirty}
        activeView={activeView}
        onNavigateView={handleNavigateView}
        liveStatus={liveStatus}
        onOpenSettings={() => setSettingsOpen(true)}
      />

      <div className="soc-main-shell">
        <LeftPalette
          collapsed={leftCollapsed}
          onToggleCollapse={() => setLeftCollapsed((p) => !p)}
          onAddNode={(type) => addNetworkNode(type)}
          nodeCount={nodes.length}
          edgeCount={edges.length}
          isBusy={isBusy}
          selectedNode={selectedNode}
          edges={edges}
          liveStatus={liveStatus}
          getNodeType={getNodeType}
          getNodeBaseLabel={getNodeBaseLabel}
          getNodeLabel={getNodeLabel}
          onRenameNode={renameDeviceById}
          onDuplicateNode={duplicateDeviceById}
          onDeleteNode={deleteDeviceById}
        />

        <div className="soc-center-column">
          {statusMessage && (
            <div className={`soc-toast toast-${statusMessage.tone}`}>
              <span>{statusMessage.text}</span>
              <button
                type="button"
                className="toast-close"
                onClick={() => setStatusMessage(null)}
                aria-label="Dismiss notification"
              >
                <X size={14} />
              </button>
            </div>
          )}

          <div
            ref={canvasWrapperRef}
            className={`soc-canvas-wrap tool-cursor-${activeTool}`}
            style={{ pointerEvents: isClearing ? "none" : "auto" }}
            onDragOver={handleCanvasDragOver}
            onDrop={handleCanvasDrop}
          >
            {/* Floating Canvas Toolbar */}
            <div className="canvas-floating-toolbar" role="toolbar" aria-label="Canvas controls">
              <button
                type="button"
                className={`ft-btn ${activeTool === "select" ? "ft-btn-active" : ""}`}
                onClick={() => setActiveTool("select")}
                title="Select & Move (V)"
              >
                <MousePointer size={15} />
              </button>
              <button
                type="button"
                className={`ft-btn ${activeTool === "connect" ? "ft-btn-active" : ""}`}
                onClick={() => setActiveTool("connect")}
                title="Connect Mode (C)"
              >
                <GitCommitHorizontal size={15} />
              </button>
              <button
                type="button"
                className={`ft-btn ft-btn-danger ${
                  activeTool === "delete" ? "ft-btn-delete-active" : ""
                }`}
                onClick={() => setActiveTool("delete")}
                title="Delete Mode (X)"
              >
                <Trash2 size={15} />
              </button>

              <span className="ft-sep" />

              <button
                type="button"
                className="ft-btn"
                disabled={historyPast.length === 0 || isBusy}
                onClick={handleUndo}
                title="Undo (Ctrl+Z)"
              >
                <Undo2 size={15} />
              </button>
              <button
                type="button"
                className="ft-btn"
                disabled={historyFuture.length === 0 || isBusy}
                onClick={handleRedo}
                title="Redo (Ctrl+Y)"
              >
                <Redo2 size={15} />
              </button>

              <span className="ft-sep" />

              <button
                type="button"
                className="ft-btn"
                onClick={() => zoomIn({ duration: 150 })}
                title="Zoom In"
              >
                <ZoomIn size={15} />
              </button>
              <button
                type="button"
                className="ft-btn"
                onClick={() => zoomOut({ duration: 150 })}
                title="Zoom Out"
              >
                <ZoomOut size={15} />
              </button>
              <button
                type="button"
                className="ft-btn"
                onClick={() => fitView({ padding: 0.32, duration: 200 })}
                title="Fit to Screen"
              >
                <Maximize2 size={15} />
              </button>
              <button
                type="button"
                className="ft-btn"
                disabled={nodes.length === 0}
                onClick={handleAutoArrange}
                title="Auto Arrange Topology"
              >
                <LayoutGrid size={15} />
                <span className="ft-label">Arrange</span>
              </button>

              <span className="ft-sep" />

              <button
                type="button"
                className="ft-btn ft-btn-primary"
                disabled={isBusy}
                onClick={saveTopology}
                title="Save Topology to Backend"
              >
                <Save size={14} />
                <span className="ft-label">Save</span>
              </button>
              <button
                type="button"
                className="ft-btn ft-btn-danger"
                disabled={isBusy || (nodes.length === 0 && edges.length === 0)}
                onClick={clearTopology}
                title="Clear Topology"
              >
                <Trash2 size={14} />
                <span className="ft-label">Clear</span>
              </button>
            </div>

            {nodes.length === 0 && (
              <div className="canvas-empty-guide">
                <h3>Design Your SDN Topology</h3>
                <p>
                  Drag or click devices from the left palette to place them on
                  the canvas, drag between port handles to create weighted links,
                  and calculate Dijkstra routes or deploy live to Mininet +
                  OS-Ken.
                </p>
                <div className="empty-guide-hints">
                  <span>Click / Drag: Add Devices</span>
                  <span>Double-click Link: Edit Weight</span>
                  <span>Right-click Node: Context Menu</span>
                  <span>Del / Backspace: Remove Selected</span>
                </div>
              </div>
            )}

            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={NODE_TYPES}
              edgeTypes={EDGE_TYPES}
              onNodeClick={handleNodeClick}
              onEdgeClick={handleEdgeClick}
              onNodeContextMenu={handleNodeContextMenu}
              onPaneClick={() => {
                setSelectedNodeId("");
                setContextMenu(null);
              }}
              onEdgeDoubleClick={(_, edge) => editLinkWeight(edge.id)}
              defaultEdgeOptions={{
                type: "packetEdge",
              }}
              onNodesChange={handleNodesChange}
              onEdgesChange={handleEdgesChange}
              onConnect={onConnect}
              nodesDraggable={activeTool === "select"}
              nodesConnectable={activeTool !== "delete"}
              elementsSelectable={true}
              selectionOnDrag={false}
              deleteKeyCode={["Backspace", "Delete"]}
              fitView
              fitViewOptions={{ padding: 0.32 }}
            >
              <Background
                variant="dots"
                color="#26324d"
                gap={22}
                size={1.4}
              />
              <MiniMap
                nodeColor="#3b82f6"
                maskColor="rgba(8, 12, 22, 0.75)"
              />
            </ReactFlow>

            <NodeContextMenu
              menu={contextMenu}
              onViewDetails={(id) => {
                setSelectedNodeId(id);
                setRightCollapsed(false);
              }}
              onRename={renameDeviceById}
              onDuplicate={duplicateDeviceById}
              onDelete={deleteDeviceById}
              onClose={() => setContextMenu(null)}
            />
          </div>
        </div>

        <RightInspector
          collapsed={rightCollapsed}
          onToggleCollapse={() => setRightCollapsed((p) => !p)}
          nodes={nodes}
          edges={edges}
          getNodeType={getNodeType}
          getNodeBaseLabel={getNodeBaseLabel}
          getNodeLabel={getNodeLabel}
          source={source}
          destination={destination}
          onChangeSource={(val) => {
            setSource(val);
            clearRouteSelectionState();
          }}
          onChangeDestination={(val) => {
            setDestination(val);
            clearRouteSelectionState();
          }}
          onCalculateRoute={calculateRoute}
          onCalculateAlternatives={calculateMultipleRoutes}
          packetAnimationEnabled={packetAnimationEnabled}
          onTogglePacketAnimation={() => setPacketAnimationEnabled((p) => !p)}
          routeResult={routeResult}
          availableRoutes={availableRoutes}
          onHighlightRoute={highlightRoute}
          onInstallLiveRoute={handleInstallLiveRoute}
          isLiveRunning={Boolean(liveStatus?.running)}
          isBusy={isBusy}
          isLiveBusy={isLiveBusy}
          selectedLinkKey={selectedLinkKey}
          onChangeSelectedLinkKey={setSelectedLinkKey}
          selectedSwitchId={selectedSwitchId}
          onChangeSelectedSwitchId={setSelectedSwitchId}
          onFailGraphLink={() => handleLinkAction("fail")}
          onRestoreGraphLink={() => handleLinkAction("restore")}
          onFailGraphSwitch={() => handleSwitchAction("fail")}
          onRestoreGraphSwitch={() => handleSwitchAction("restore")}
        />
      </div>

      {/* Collapsible Bottom Monitoring Drawer */}
      <section
        className={`soc-bottom-drawer ${
          bottomExpanded ? "drawer-expanded" : "drawer-collapsed"
        }`}
        aria-label="Network Monitoring and Analytics Drawer"
      >
        <div className="drawer-bar">
          <div className="drawer-tabs" role="tablist" aria-label="Monitoring Tabs">
            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "live"}
              className={`drawer-tab ${
                activeBottomTab === "live" ? "drawer-tab-active" : ""
              }`}
              onClick={() => {
                setActiveBottomTab("live");
                setBottomExpanded(true);
              }}
            >
              <span>LIVE MININET &amp; OS-KEN</span>
              <span className="tab-pill">
                {liveStatus?.running ? "RUNNING" : "IDLE"}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "analytics"}
              className={`drawer-tab ${
                activeBottomTab === "analytics" ? "drawer-tab-active" : ""
              }`}
              onClick={() => {
                setActiveBottomTab("analytics");
                setBottomExpanded(true);
                refreshAnalytics();
              }}
            >
              <span>REAL-TIME ANALYTICS</span>
              <span className="tab-pill">
                {(liveAnalytics?.latency_samples?.length || 0) +
                  (liveAnalytics?.throughput_samples?.length || 0)}
              </span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeBottomTab === "simulation"}
              className={`drawer-tab ${
                activeBottomTab === "simulation" ? "drawer-tab-active" : ""
              }`}
              onClick={() => {
                setActiveBottomTab("simulation");
                setBottomExpanded(true);
              }}
            >
              <span>GRAPH SIMULATION METRICS</span>
              <span className="tab-pill tab-pill-sim">SIMULATED</span>
            </button>
          </div>

          <button
            type="button"
            className="drawer-toggle-btn"
            onClick={() => setBottomExpanded((p) => !p)}
            title={
              bottomExpanded ? "Collapse Monitoring Panel" : "Expand Monitoring Panel"
            }
          >
            {bottomExpanded ? (
              <>
                <ChevronDown size={15} />
                <span>Collapse</span>
              </>
            ) : (
              <>
                <ChevronUp size={15} />
                <span>Expand</span>
              </>
            )}
          </button>
        </div>

        {bottomExpanded && (
          <div className="drawer-content">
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
                onToggleAutoRefresh={() => setAnalyticsAutoRefresh((p) => !p)}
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
          </div>
        )}
      </section>

      {settingsOpen && (
        <div
          className="soc-modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Simulator Settings"
        >
          <div className="soc-modal">
            <div className="soc-modal-header">
              <h3>Platform Settings</h3>
              <button
                type="button"
                className="toast-close"
                onClick={() => setSettingsOpen(false)}
                aria-label="Close settings"
              >
                <X size={16} />
              </button>
            </div>
            <div className="soc-modal-body">
              <div className="setting-row">
                <span>Backend API Endpoint</span>
                <code>
                  {import.meta.env.VITE_API_BASE_URL || "http://localhost:5000"}
                </code>
              </div>
              <div className="setting-row">
                <span>Animated Packet Pulse</span>
                <button
                  type="button"
                  className="secondary-action-btn"
                  onClick={() => setPacketAnimationEnabled((p) => !p)}
                >
                  {packetAnimationEnabled ? "Enabled" : "Disabled"}
                </button>
              </div>
              <div className="setting-row">
                <span>Live Telemetry Auto-Refresh (3s)</span>
                <button
                  type="button"
                  className="secondary-action-btn"
                  onClick={() => setAnalyticsAutoRefresh((p) => !p)}
                >
                  {analyticsAutoRefresh ? "Enabled" : "Disabled"}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function App() {
  return (
    <ReactFlowProvider>
      <SimulatorWorkspace />
    </ReactFlowProvider>
  );
}

export default App;
