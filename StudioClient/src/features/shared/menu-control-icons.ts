import type { MenuIcon } from "./MenuGlyph";
import { panelKind, type PanelId, type PanelKind } from "../docking/layout";
import type { ResourceMenuIcon } from "./MenuGlyph";

export const menuControlIcons = {
  dockLeft: "dockLeft",
  dockRight: "dockRight",
  dockTop: "dockTop",
  dockBottom: "dockBottom",
  float: "floatPanel",
  maximize: "fit",
  restore: "restorePanel",
  close: "close",
  reset: { resource: "layout", action: "reset" },
  defaultModel: "sparkle",
  steer: "right",
  queue: "clock",
} satisfies Record<string, MenuIcon>;

export const dockDirectionIcons = {
  left: menuControlIcons.dockLeft,
  right: menuControlIcons.dockRight,
  top: menuControlIcons.dockTop,
  bottom: menuControlIcons.dockBottom,
} as const;

const panelResources: Record<PanelKind, ResourceMenuIcon["resource"]> = {
  conversation: "sessions",
  changes: "changeSets",
  browser: "browserPages",
  context: "sessionContext",
  trace: "events",
  processes: "processes",
  checkpoints: "checkpoints",
  verification: "browserVerification",
  files: "workspaces",
  picker: "layout",
};

export function mergePanelIcon(panel: PanelId): ResourceMenuIcon {
  return { resource: panelResources[panelKind(panel)!], action: "merge" };
}
