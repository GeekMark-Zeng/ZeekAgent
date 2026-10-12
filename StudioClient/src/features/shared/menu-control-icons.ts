import type { MenuIcon } from "./MenuGlyph";
import type { PanelId } from "../docking/layout";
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
  build: "code",
  ultrabuild: "users",
  deepbuild: "brain",
  plan: "tree",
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

const panelResources: Record<PanelId, ResourceMenuIcon["resource"]> = {
  conversation: "sessions",
  changes: "changeSets",
  context: "sessionContext",
  run: "runs",
  output: "events",
  processes: "processes",
  checkpoints: "checkpoints",
};

export function mergePanelIcon(panel: PanelId): ResourceMenuIcon {
  return { resource: panelResources[panel], action: "merge" };
}
