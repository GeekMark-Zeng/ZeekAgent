import type { DockviewApi, SerializedDockview } from "dockview-react";

export function restoreDockLayout(api: DockviewApi, saved: SerializedDockview) {
  api.fromJSON(structuredClone(saved), { reuseExistingPanels: true });
}
