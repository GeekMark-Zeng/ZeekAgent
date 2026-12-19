import type { DockviewApi, SerializedDockview } from "dockview-react";
import { fixSessionGroup } from "./fixed-session";

export function restoreDockLayout(api: DockviewApi, saved: SerializedDockview) {
  api.fromJSON(structuredClone(saved), { reuseExistingPanels: true });
  fixSessionGroup(api);
}
