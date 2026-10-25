import type { DockviewApi, SerializedDockview } from "dockview-react";

export const dockGap = 4;
type GridNode = SerializedDockview["grid"]["root"];

export function restoreDockLayout(api: DockviewApi, saved: SerializedDockview) {
  const value = structuredClone(saved);
  const restoreAllocations = (node: GridNode) => {
    if (node.type !== "branch" || !Array.isArray(node.data)) return;
    const visible = node.data.filter(child => child.visible !== false);
    const allowance = dockGap * Math.max(0, visible.length - 1) / Math.max(1, visible.length);
    for (const child of node.data) {
      restoreAllocations(child);
      // Dockview serializes visible content boxes but restores split allocations.
      // Reintroduce the gap share once, before its layout subtracts that share.
      // Hidden nodes already serialize their cached allocation, not a content box.
      if (child.visible !== false && typeof child.size === "number" && child.size > 0) child.size += allowance;
    }
  };
  restoreAllocations(value.grid.root);
  api.fromJSON(value, { reuseExistingPanels: true });
}
