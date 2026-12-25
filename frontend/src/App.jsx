
import { useCallback, useState } from "react";
import axios from "axios";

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

let nodeCounters = {
  host: 1,
  switch: 1,
  router: 1,
};

function App() {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);

  const [source, setSource] = useState("");
  const [destination, setDestination] = useState("");

  const [routeResult, setRouteResult] = useState(null);
  const [availableRoutes, setAvailableRoutes] = useState([]);
  const [isClearing, setIsClearing] = useState(false);
  // Highlight the selected route on the network canvas
  const highlightRoute = (path) => {

    setEdges((currentEdges) =>
      currentEdges.map((edge) => {
        const isOnRoute = path.some(
          (nodeId, index) =>
            index < path.length - 1 &&
            (
              (edge.source === nodeId &&
                edge.target === path[index + 1]) ||
              (edge.target === nodeId &&
                edge.source === path[index + 1])
            )
        );

        return {
          ...edge,
          animated: isOnRoute,
          style: {
            stroke: isOnRoute ? "#22c55e" : "#64748b",
            strokeWidth: isOnRoute ? 4 : 1.5,
          },
        };
      })
    );
  };
  // Calculate shortest route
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
      await syncTopology();
      const response = await axios.post(
        "http://localhost:5000/api/route",
        { source, destination }
      );

      setRouteResult(response.data);
      highlightRoute(response.data.path);
    } catch (error) {
      console.error("Routing error:", error);

      setRouteResult({
        error:
          error.response?.data?.error ||
          "Unable to calculate route. Check backend connection.",
      });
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
      await syncTopology();
      const response = await axios.post(
        "http://localhost:5000/api/routes",
        { source, destination }
      );

      setAvailableRoutes(response.data.routes);
    } catch (error) {
      console.error("Alternative routing error:", error);

      setAvailableRoutes([]);

      alert(
        error.response?.data?.error ||
        "Unable to calculate alternative routes."
      );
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
              label: `Cost: ${weight}`,
              data: { weight },
            },
            eds
          )
        );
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
                label: `Cost: ${weight}`,
                data: { ...item.data, weight },
              }
            : item
        )
      );
    };
  // Add network nodes
  const addNetworkNode = (type) => {
    if (nodes.length >= 40) {
      alert("Maximum limit of 40 network nodes reached!");
      return;
    }

    const labels = {
      host: "Host",
      switch: "Switch",
      router: "Router",
    };

    const count = nodeCounters[type]++;
    const id = `${type}-${count}`;

    const newNode = {
      id,
      position: {
        x: 150 + Math.random() * 350,
        y: 100 + Math.random() * 250,
      },
      data: {
        label: `${labels[type]} ${count}`,
      },
      style: {
        background:
          type === "host"
            ? "#164e63"
            : type === "switch"
            ? "#5b21b6"
            : "#9a3412",
        color: "#ffffff",
        border: "1px solid #a78bfa",
        borderRadius: "10px",
        padding: "15px",
        width: 110,
        textAlign: "center",
      },
    };

    setNodes((nds) => [...nds, newNode]);
  };

  const syncTopology = async () => {
    return axios.post(
      "http://localhost:5000/api/topology",
      {
        nodes: nodes.map((node) => ({
          id: node.id,
          type: node.id.split("-")[0],
          label: node.data.label,
        })),
        edges: edges.map((edge) => ({
          source: edge.source,
          target: edge.target,
          weight: edge.data?.weight ?? 1,
        })),
      }
    );
  };

  // Save topology
  const saveTopology = async () => {
    try {
      const response = await syncTopology();
      alert(response.data.message);
    } catch (error) {
      console.error("Error saving topology:", error);
      alert(
        error.response?.data?.error ||
        "Could not save topology. Check backend connection."
      );
    }
  };

  // Clear topology
  const clearTopology = async () => {
    setIsClearing(true);

    try {
      await axios.delete("http://localhost:5000/api/topology");
    } catch (error) {
      console.error("Error clearing topology:", error);
      alert(
        error.response?.data?.error ||
        "Could not clear topology from the backend."
      );
      return;
    } finally {
      setIsClearing(false);
    }

    setNodes([]);
    setEdges([]);

    setSource("");
    setDestination("");

    setRouteResult(null);
    setAvailableRoutes([]);

    nodeCounters = {
      host: 1,
      switch: 1,
      router: 1,
    };
  };

  return (
    <div className="app-container">

      <header className="topbar">
        <div>
          <h1>SDN Routing Simulator</h1>
          <p>Interactive Network Topology Designer</p>
        </div>

        <div className="status">
          <span className="status-dot"></span>
          Network Designer
        </div>
      </header>

      <div className="workspace">

        <aside className="sidebar">

          <h2>Network Nodes</h2>

          <p className="sidebar-description">
            Add devices to your network
          </p>

          <button disabled={isClearing} onClick={() => addNetworkNode("host")}>
            + Add Host
          </button>

          <button disabled={isClearing} onClick={() => addNetworkNode("switch")}>
            + Add Switch
          </button>

          <button disabled={isClearing} onClick={() => addNetworkNode("router")}>
            + Add Router
          </button>

          <div className="divider"></div>

          <h3>Topology Information</h3>

          <div className="info-card">
            <span>Total Nodes</span>
            <strong>{nodes.length}</strong>
          </div>

          <div className="info-card">
            <span>Total Connections</span>
            <strong>{edges.length}</strong>
          </div>

          <button disabled={isClearing} onClick={saveTopology}>
            Save Topology
          </button>

          <button
            className="clear-button"
            disabled={isClearing}
            onClick={clearTopology}
          >
            Clear Topology
          </button>

        </aside>

        <main className="canvas-section">

          <div className="routing-panel">

            <h3>Shortest Path Routing</h3>

            <label>Source Node</label>

            <select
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
                  {node.data.label}
                </option>
              ))}
            </select>

            <label>Destination Node</label>

            <select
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
                  {node.data.label}
                </option>
              ))}
            </select>

            <button disabled={isClearing} onClick={calculateRoute}>
              Calculate Shortest Route
            </button>

            <button disabled={isClearing} onClick={calculateMultipleRoutes}>
              Find Alternative Routes
            </button>

            {/* Shortest route result */}

            {routeResult && (
              <div className="route-result">

                {routeResult.error ? (
                  <p>{routeResult.error}</p>
                ) : (
                  <>
                    <h4>Shortest Route</h4>

                    <p>
                      <strong>Path:</strong>{" "}
                      {routeResult.path
                        .map(
                          (id) =>
                            nodes.find(
                              (node) => node.id === id
                            )?.data.label || id
                        )
                        .join(" → ")}
                    </p>

                    <p>
                      <strong>Total Cost:</strong>{" "}
                      {routeResult.total_cost}
                    </p>

                    <p>
                      <strong>Hops:</strong>{" "}
                      {routeResult.hops}
                    </p>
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
                      {route.path
                        .map(
                          (id) =>
                            nodes.find(
                              (node) => node.id === id
                            )?.data.label || id
                        )
                        .join(" → ")}
                    </p>

                    <p>
                      <strong>Total Cost:</strong>{" "}
                      {route.total_cost}
                    </p>

                    <p>
                      <strong>Hops:</strong>{" "}
                      {route.hops}
                    </p>
                    <button onClick={() => highlightRoute(route.path)}>
  Highlight This Route
</button>

                    <hr />

                  </div>
                ))}

              </div>
            )}

          </div>

          <div className="canvas-header">
            <div>
              <h2>Network Canvas</h2>

              <p>
                Add devices and connect them by dragging between handles.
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
              onEdgeDoubleClick={(_, edge) => editLinkWeight(edge.id)}
              defaultEdgeOptions={{
  type: "default",
  labelStyle: { fill: "#ffffff", fontWeight: 600 },
  labelBgStyle: { fill: "#171923" },
}}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              deleteKeyCode="Backspace"
              fitView
            >
              <Background color="#444" gap={20} />
              <Controls />
              <MiniMap />
            </ReactFlow>

          </div>

        </main>

      </div>

    </div>
  );
}

export default App;
