import axios from "axios";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:5000";

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

export const getTopology = () => apiClient.get("/api/topology");

export const saveTopology = (payload) =>
  apiClient.post("/api/topology", payload);

export const clearTopology = () => apiClient.delete("/api/topology");

export const calculateShortestRoute = (source, destination) =>
  apiClient.post("/api/route", { source, destination });

export const calculateAlternativeRoutes = (source, destination) =>
  apiClient.post("/api/routes", { source, destination });

export const failLink = (source, target) =>
  apiClient.post("/api/simulation/fail-link", { source, target });

export const restoreLink = (source, target) =>
  apiClient.post("/api/simulation/restore-link", { source, target });

export const failSwitch = (switchId) =>
  apiClient.post("/api/simulation/fail-switch", { switch_id: switchId });

export const restoreSwitch = (switchId) =>
  apiClient.post("/api/simulation/restore-switch", { switch_id: switchId });

export const getMetrics = () => apiClient.get("/api/metrics");

export const getLiveStatus = () => apiClient.get("/api/live/status");

export const startLiveNetwork = (payload) =>
  apiClient.post("/api/live/start", payload || {});

export const stopLiveNetwork = () => apiClient.post("/api/live/stop");

export const verifyLiveNetwork = () => apiClient.post("/api/live/verify");

export const installLiveRoute = (source, destination, path) =>
  apiClient.post("/api/live/install-route", { source, destination, path });

export const pingLivePair = (source, destination, count = 4) =>
  apiClient.post("/api/live/ping-pair", { source, destination, count });

export const getLiveFlows = () => apiClient.get("/api/live/flows");

export const getLiveMetrics = () => apiClient.get("/api/live/metrics");

export const failLiveLink = (source, target) =>
  apiClient.post("/api/live/fail-link", { source, target });

export const restoreLiveLink = (source, target) =>
  apiClient.post("/api/live/restore-link", { source, target });

export const failLiveSwitch = (switchId) =>
  apiClient.post("/api/live/fail-switch", { switch_id: switchId });

export const restoreLiveSwitch = (switchId) =>
  apiClient.post("/api/live/restore-switch", { switch_id: switchId });

export const getLiveAnalytics = () => apiClient.get("/api/live/analytics");

export const resetLiveAnalytics = () =>
  apiClient.post("/api/live/analytics/reset");

export const getLiveTelemetry = () => apiClient.get("/api/live/telemetry");

export const measureLiveThroughput = (source, destination, duration = 3) =>
  apiClient.post("/api/live/throughput", { source, destination, duration });
