/**
 * Collision-aware placement and smart layered Auto Arrange for SDN topologies.
 * Supports linear, tree, diamond, mesh, disconnected, and larger topologies
 * without modifying graph edges, weights, or routing calculations.
 */

export const NODE_PLACEMENT = {
  startX: 80,
  startY: 70,
  stepX: 175,
  stepY: 120,
  columns: 5,
  minClearanceX: 140,
  minClearanceY: 96,
};

export function hasPositionCollision(candidate, existingNodes) {
  return existingNodes.some(
    (node) =>
      Math.abs((node.position?.x ?? 0) - candidate.x) <
        NODE_PLACEMENT.minClearanceX &&
      Math.abs((node.position?.y ?? 0) - candidate.y) <
        NODE_PLACEMENT.minClearanceY
  );
}

export function findNextAvailablePosition(existingNodes) {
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
    x:
      NODE_PLACEMENT.startX +
      (existingNodes.length % NODE_PLACEMENT.columns) * NODE_PLACEMENT.stepX,
    y:
      NODE_PLACEMENT.startY +
      Math.floor(existingNodes.length / NODE_PLACEMENT.columns) *
        NODE_PLACEMENT.stepY,
  };
}

/**
 * Automatically arrange nodes into non-overlapping layers using BFS over
 * connected components, prioritizing hosts/servers as edge layers and
 * switches/routers in intermediate layers.
 */
export function autoArrangeNodes(nodes, edges) {
  if (!Array.isArray(nodes) || nodes.length === 0) {
    return nodes;
  }

  const adj = new Map();
  nodes.forEach((n) => adj.set(n.id, []));
  edges.forEach((e) => {
    if (adj.has(e.source) && adj.has(e.target)) {
      adj.get(e.source).push(e.target);
      adj.get(e.target).push(e.source);
    }
  });

  const getType = (n) => n.data?.nodeType || n.id.split("-")[0];

  // Order roots: endpoints with degree 1 first, then lowest degree, then id
  const sortedSeeds = [...nodes].sort((a, b) => {
    const aType = getType(a);
    const bType = getType(b);
    const aEnd = aType === "host" || aType === "server" ? 0 : 1;
    const bEnd = bType === "host" || bType === "server" ? 0 : 1;
    if (aEnd !== bEnd) return aEnd - bEnd;
    const degDiff = adj.get(a.id).length - adj.get(b.id).length;
    if (degDiff !== 0) return degDiff;
    return a.id.localeCompare(b.id);
  });

  const visited = new Set();
  const positions = new Map();
  let componentOffsetY = 95;

  const colSpacing = 195;
  const rowSpacing = 125;
  const startX = 90;

  // Place isolated (degree-0) nodes first in a compact horizontal grid
  const isolated = sortedSeeds.filter((n) => (adj.get(n.id) || []).length === 0);
  if (isolated.length > 0) {
    const cols = Math.min(4, Math.max(2, Math.ceil(Math.sqrt(isolated.length))));
    isolated.forEach((n, idx) => {
      visited.add(n.id);
      positions.set(n.id, {
        x: Math.round(startX + (idx % cols) * colSpacing),
        y: Math.round(componentOffsetY + Math.floor(idx / cols) * rowSpacing),
      });
    });
    const isolatedRows = Math.ceil(isolated.length / cols);
    componentOffsetY += isolatedRows * rowSpacing + 30;
  }

  for (const seed of sortedSeeds) {
    if (visited.has(seed.id)) continue;

    // BFS layers for this connected component
    const layerOf = new Map();
    const queue = [seed.id];
    visited.add(seed.id);
    layerOf.set(seed.id, 0);

    while (queue.length > 0) {
      const curr = queue.shift();
      const currLayer = layerOf.get(curr);
      for (const nxt of adj.get(curr) || []) {
        if (!visited.has(nxt)) {
          visited.add(nxt);
          layerOf.set(nxt, currLayer + 1);
          queue.push(nxt);
        }
      }
    }

    // Group component nodes by layer
    const layers = new Map();
    for (const [id, layer] of layerOf.entries()) {
      if (!layers.has(layer)) layers.set(layer, []);
      layers.get(layer).push(id);
    }

    const maxLayerSize = Math.max(
      ...Array.from(layers.values()).map((arr) => arr.length),
      1
    );
    const componentHeight = maxLayerSize * rowSpacing;

    const sortedLayers = Array.from(layers.keys()).sort((a, b) => a - b);
    for (const layerIdx of sortedLayers) {
      const ids = layers.get(layerIdx).sort();
      const layerHeight = (ids.length - 1) * rowSpacing;
      const topY = componentOffsetY + (componentHeight - rowSpacing - layerHeight) / 2;

      ids.forEach((id, idx) => {
        positions.set(id, {
          x: Math.round(startX + layerIdx * colSpacing),
          y: Math.round(topY + idx * rowSpacing),
        });
      });
    }

    componentOffsetY += componentHeight + 50;
  }

  return nodes.map((node) => ({
    ...node,
    position: positions.get(node.id) || node.position,
  }));
}
