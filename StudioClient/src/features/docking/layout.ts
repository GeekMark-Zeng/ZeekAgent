import type { DockviewApi, SerializedDockview } from "dockview-react";
import type { IconName } from "../../ui";
import { restoreDockLayout } from "./layout-serialization";
import { fixSessionGroup } from "./fixed-session";
import { isEphemeralPanel, persistentLayout } from "./persistent-layout";
import {
  isAgentBrowserTabId,
  type AgentBrowserTabId,
} from "../browser/agent-browser-id";
import {
  isBrowserTabId,
  type BrowserTabId,
} from "../../../desktop/browser/tab-contract";

export const panelTitles = {
  conversation: "Main session",
  changes: "Changes",
  context: "Context",
  trace: "Trace",
  processes: "Processes",
  checkpoints: "Checkpoints",
  browser: "Browser",
} as const;
export type PanelKind = keyof typeof panelTitles;
export type PanelId = PanelKind | BrowserTabId | AgentBrowserTabId;
export const panelIcons: Record<PanelKind, IconName> = {
  conversation: "chat",
  changes: "diff",
  browser: "globe",
  context: "files",
  trace: "activity",
  processes: "cpu",
  checkpoints: "history",
};
export const panelIds = Object.keys(panelTitles) as PanelKind[];
export const panelDescriptions: Record<PanelKind, string> = {
  conversation: "Read the session and send instructions.",
  changes: "Review workspace and task file changes.",
  context: "Inspect the context window and retained content.",
  trace: "Inspect tool calls, reasoning and execution events.",
  processes: "Manage commands and background processes.",
  checkpoints: "Review saved progress and recovery points.",
  browser: "Browse webpages in separate tabs.",
};
export function panelKind(id: string): PanelKind | undefined {
  return isBrowserTabId(id) || isAgentBrowserTabId(id)
    ? "browser"
    : Object.hasOwn(panelTitles, id)
      ? (id as PanelKind)
      : undefined;
}
export function panelTitle(id: string, t: (value: string) => string) {
  const kind = panelKind(id);
  return kind === "browser" ? t("New tab") : kind ? t(panelTitles[kind]) : "";
}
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
  const browsers = api.panels.filter((panel) => isBrowserTabId(panel.id));
  if (isBrowserTabId(id) && browsers.length >= 32) return browsers[0];
  const inspector = api.panels.find((panel) => panel.id !== "conversation");
  return api.addPanel({
    id,
    component: "studio",
    title: panelTitle(id, t),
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

export function addBrowserTab(
  api: DockviewApi,
  t: Translate,
  id: BrowserTabId = `browser:${crypto.randomUUID()}`,
) {
  const reference =
    api.activePanel && panelKind(api.activePanel.id) === "browser"
      ? api.activePanel
      : api.getPanel("browser");
  const panel = addPanel(api, id, t);
  if (panel.id === id && reference?.id !== id)
    panel.api.moveTo({ group: reference?.group || panel.group, index: 0 });
  panel.api.setActive();
  return panel;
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
    saved.openPanels = saved.openPanels?.filter(
      (id: unknown) => typeof id !== "string" || !isEphemeralPanel(id),
    );
    if (
      typeof saved.activeInspector === "string" &&
      isEphemeralPanel(saved.activeInspector)
    )
      delete saved.activeInspector;
    const cleaned = persistentLayout(layout);
    if (
      saved.version === 2 &&
      (!Array.isArray(saved.openPanels) ||
        !saved.openPanels.includes("conversation") ||
        saved.openPanels.length > panelIds.length + 31 ||
        saved.openPanels.filter(isBrowserTabId).length > 32 ||
        saved.openPanels.some(
          (id: unknown) => typeof id !== "string" || !panelKind(id),
        ) ||
        new Set(saved.openPanels).size !== saved.openPanels.length ||
        (saved.activeInspector !== undefined &&
          (typeof saved.activeInspector !== "string" ||
            !panelKind(saved.activeInspector))))
    )
      return null;
    const ids = Object.keys(cleaned.panels);
    if (
      ids.length > panelIds.length + 31 ||
      ids.filter(isBrowserTabId).length > 32 ||
      ids.some((id) => !panelKind(id))
    )
      return null;
    // Persist layout only. Service data, component parameters and external windows are never restored.
    for (const id of ids) {
      const panel = cleaned.panels[id];
      if (panel.id !== id || panel.contentComponent !== "studio") return null;
      cleaned.panels[id] = {
        id,
        contentComponent: "studio",
        renderer: "always",
        minimumWidth: id === "conversation" ? 440 : 0,
        minimumHeight: 0,
      };
    }
    return cleaned;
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
        for (const id of metadata.openPanels)
          if (typeof id === "string" && panelKind(id) && !isEphemeralPanel(id))
            addPanel(api, id as PanelId, t);
        if (!isEphemeralPanel(metadata.activeInspector || ""))
          api.getPanel(metadata.activeInspector)?.api.setActive();
      }
    }
  } catch {
    restoreDockLayout(api, fallback);
  }
  if (!api.getPanel("conversation")) restoreDockLayout(api, fallback);
  for (const panel of api.panels)
    if (panelKind(panel.id) !== "browser" || !panel.api.title)
      panel.api.setTitle(panelTitle(panel.id, t));
}

export function saveLayout(
  api: DockviewApi,
  state?: PersistedDockLayout,
): boolean {
  try {
    const persisted = state || {
      layout: api.toJSON(),
      openPanels: api.panels.map((panel) => panel.id as PanelId),
    };
    const layout = persistentLayout(persisted.layout);
    for (const [id, panel] of Object.entries(layout.panels)) {
      if (isBrowserTabId(id)) {
        delete panel.title;
        delete panel.params;
      }
    }
    localStorage.setItem(
      layoutStorageKey,
      JSON.stringify({
        version: 2,
        ...persisted,
        openPanels: persisted.openPanels.filter((id) => !isEphemeralPanel(id)),
        activeInspector:
          persisted.activeInspector &&
          !isEphemeralPanel(persisted.activeInspector)
            ? persisted.activeInspector
            : undefined,
        layout,
      }),
    );
    return true;
  } catch {
    return false;
  }
}
