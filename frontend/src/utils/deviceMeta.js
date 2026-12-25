import { Monitor, Network, Router, Server, Shield } from "lucide-react";

export const DEVICE_META = {
  host: {
    Icon: Monitor,
    tag: "HOST",
    accent: "#38bdf8",
    glow: "rgba(56, 189, 248, 0.24)",
  },
  server: {
    Icon: Server,
    tag: "SERVER",
    accent: "#a855f7",
    glow: "rgba(168, 85, 247, 0.24)",
  },
  switch: {
    Icon: Network,
    tag: "SWITCH",
    accent: "#22d3ee",
    glow: "rgba(34, 211, 238, 0.24)",
  },
  router: {
    Icon: Router,
    tag: "ROUTER",
    accent: "#f59e0b",
    glow: "rgba(245, 158, 11, 0.24)",
  },
  firewall: {
    Icon: Shield,
    tag: "FIREWALL",
    accent: "#fb7185",
    glow: "rgba(251, 113, 133, 0.24)",
  },
};
