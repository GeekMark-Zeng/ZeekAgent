import type { DockviewApi, SerializedDockview } from "dockview-react";
import type { IconName } from "../../ui";
import { restoreDockLayout } from "./layout-serialization";
import { fixSessionGroup } from "./fixed-session";

export const panelTitles = {
  conversation: "Main session",
  changes: "Changes",
  context: "Context",
  trace: "Trace",
  processes: "Processes",
  checkpoints: "Checkpoints",
  browser: "Browser",
} as const;
export type PanelId = keyof typeof panelTitles;
export const panelIcons: Record<PanelId, IconName> = {
  conversation: "chat",
  changes: "diff",
  browser: "files",
  context: "files",
  trace: "activity",
  processes: "cpu",
  checkpoints: "history",
};
export const panelIds = Object.keys(panelTitles) as PanelId[];
export const layoutStorageKey = "zeek-studio-dock-layout";
type Translate = (value: string) => string;
export interface PersistedDockLayout {
  layout: SerializedDockview;
  openPanels: PanelId[];
  activeInspector?: PanelId;
}

export function addPanel(api: DockviewApi, id: PanelId, t: Translate) {
  const existing = api.getPanel(id);
  if (existing) return existing;
  const inspector = api.panels.find((panel) => panel.id !== "conversation");
  return api.addPanel({
    id,
    component: "studio",
    title: t(panelTitles[id]),
    renderer: "always",
    minimumWidth: id === "conversation" ? 440 : 0,
    minimumHeight: 0,
    position:
      inspector && id !== "conversation"
        ? { referencePanel: inspector.id, direction: "within" }
        : api.getPanel("conversation")
          ? { referencePanel: "conversation", direction: "right" }
          : undefined,
  });
}

export function defaultLayout(
  api: DockviewApi,
  t: Translate,
): SerializedDockview {
  addPanel(api, "conversation", t);
  addPanel(api, "changes", t);
  for (const id of [
    "context",
    "trace",
    "processes",
    "checkpoints",
    "browser",
  ] as const) {
    addPanel(api, id, t).api.moveTo({ group: api.getPanel("changes")!.group });
  }
  api.getPanel("changes")!.api.setActive();
  api.getPanel("changes")!.api.setSize({ width: 360 });
  api.getPanel("conversation")!.api.setActive();
  fixSessionGroup(api);
  return api.toJSON();
}

export function showPanel(api: DockviewApi, id: PanelId, t: Translate) {
  api.exitMaximizedGroup();
  const panel = addPanel(api, id, t);
  panel.api.setActive();
}

export type DockDestination = "left" | "right" | "top" | "bottom" | "float";
export function movePanel(
  api: DockviewApi,
  id: PanelId,
  destination: DockDestination,
) {
  const panel = api.getPanel(id);
  if (!panel || id === "conversation") return;
  api.exitMaximizedGroup();
  if (destination === "float") {
    api.addFloatingGroup(panel, {
      x: 24,
      y: 24,
      width: Math.max(180, Math.min(520, api.width - 48)),
      height: Math.max(90, Math.min(380, api.height - 48)),
    });
  } else {
    const direction =
      destination === "top"
        ? "above"
        : destination === "bottom"
          ? "below"
          : destination;
    const group = api.addGroup({ direction });
    panel.api.moveTo({ group });
  }
  panel.api.setActive();
}

export function decodeLayout(raw: string | null): SerializedDockview | null {
  if (!raw || raw.length > 80_000) return null;
  try {
    const saved = JSON.parse(raw);
    const layout = saved.layout as SerializedDockview;
    if (
      ![1, 2].includes(saved.version) ||
      !layout?.grid ||
      !layout.panels ||
      !layout.panels.conversation ||
      layout.popoutGroups?.length ||
      layout.edgeGroups
    )
      return null;
    if (
      saved.version === 2 &&
      (!Array.isArray(saved.openPanels) ||
        !saved.openPanels.includes("conversation") ||
        saved.openPanels.some(
          (id: unknown) => !panelIds.includes(id as PanelId),
        ) ||
        new Set(saved.openPanels).size !== saved.openPanels.length ||
        (saved.activeInspector !== undefined &&
          !panelIds.includes(saved.activeInspector)))
    )
      return null;
    const ids = Object.keys(layout.panels);
    if (
      ids.length > panelIds.length ||
      ids.some((id) => !panelIds.includes(id as PanelId))
    )
      return null;
    // Persist layout only. Service data, component parameters and external windows are never restored.
    for (const id of ids) {
      const panel = layout.panels[id];
      if (panel.id !== id || panel.contentComponent !== "studio") return null;
      layout.panels[id] = {
        id,
        contentComponent: "studio",
        renderer: "always",
        minimumWidth: id === "conversation" ? 440 : 0,
        minimumHeight: 0,
      };
    }
    return layout;
  } catch {
    return null;
  }
}

export function restoreLayout(
  api: DockviewApi,
  fallback: SerializedDockview,
  t: Translate,
) {
  try {
    const raw = localStorage.getItem(layoutStorageKey);
    const saved = decodeLayout(raw);
    if (raw && !saved) localStorage.removeItem(layoutStorageKey);
    if (saved) {
      restoreDockLayout(api, saved);
      const metadata = JSON.parse(raw!);
      if (metadata.version === 2) {
        for (const panel of [...api.panels])
          if (!metadata.openPanels.includes(panel.id)) panel.api.close();
        for (const id of metadata.openPanels) addPanel(api, id, t);
        api.getPanel(metadata.activeInspector)?.api.setActive();
      }
    }
  } catch {
    restoreDockLayout(api, fallback);
  }
  if (!api.getPanel("conversation")) restoreDockLayout(api, fallback);
  for (const panel of api.panels)
    panel.api.setTitle(t(panelTitles[panel.id as PanelId]));
}

export function saveLayout(
  api: DockviewApi,
  state?: PersistedDockLayout,
): boolean {
  try {
    localStorage.setItem(
      layoutStorageKey,
      JSON.stringify({
        version: 2,
        ...(state || {
          layout: api.toJSON(),
          openPanels: api.panels.map((panel) => panel.id),
        }),
      }),
    );
    return true;
  } catch {
    return false;
  }
}
