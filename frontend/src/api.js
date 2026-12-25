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
