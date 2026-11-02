import type {
  DockviewApi,
  DockviewGroupPanel,
  IDockviewPanel,
  SerializedDockview,
} from "dockview-react";
import { inspectorBreakpoint } from "../../layout/layout-breakpoints";
import { restoreDockLayout } from "./layout-serialization";
import {
  addPanel,
  panelTitle,
  panelKind,
  type PanelId,
  type PersistedDockLayout,
} from "./layout";

export interface InspectorState {
  compact: boolean;
  open: boolean;
  transient: boolean;
}

export class ResponsiveInspector {
  private snapshot: SerializedDockview | null = null;
  private wideLayout: SerializedDockview | null = null;
  private group: DockviewGroupPanel | null = null;
  private manualHidden = false;
  private peeking = false;
  private applying = false;
  private width = 0;
  private height = 0;
  private selected: PanelId = "changes";
  private state: InspectorState = {
    compact: false,
    open: true,
    transient: false,
  };
  private selectionListener;
  private dimensionListeners = new Map<string, { dispose(): void }>();
  private panelListeners;
  private scheduled = false;
  private disposed = false;

  constructor(
    private api: DockviewApi,
    private translate: (value: string) => string,
    private publish: (state: InspectorState) => void,
  ) {
    const active = api.activePanel?.id;
    const sidebar = api.panels.find((panel) => panel.id !== "conversation")
      ?.group.activePanel?.id;
    this.selected = (
      active && active !== "conversation" ? active : sidebar || "changes"
    ) as PanelId;
    const observe = (panel: IDockviewPanel) => {
      this.dimensionListeners.get(panel.id)?.dispose();
      this.dimensionListeners.set(
        panel.id,
        panel.api.onDidDimensionsChange(() => this.schedule()),
      );
    };
    for (const panel of api.panels) observe(panel);
    this.panelListeners = [
      api.onDidAddPanel(observe),
      api.onDidRemovePanel((panel) => {
        this.dimensionListeners.get(panel.id)?.dispose();
        this.dimensionListeners.delete(panel.id);
      }),
    ];
    this.selectionListener = api.onDidActivePanelChange(({ panel }) => {
      if (this.applying || !panel || panel.id === "conversation") return;
      this.selected = panel.id as PanelId;
      if (this.snapshot) {
        if (this.compact) this.peeking = true;
        else this.manualHidden = false;
        this.schedule();
      }
    });
    this.schedule();
  }

  private get compact() {
    return this.api.width > 0 && this.api.width < inspectorBreakpoint;
  }

  private schedule() {
    if (this.scheduled || this.applying || this.disposed) return;
    this.scheduled = true;
    queueMicrotask(() => {
      this.scheduled = false;
      if (!this.disposed) this.sync();
    });
  }

  sync() {
    if (this.applying || this.api.width <= 0) return;
    this.applying = true;
    try {
      const resized =
        this.width !== this.api.width || this.height !== this.api.height;
      this.width = this.api.width;
      this.height = this.api.height;
      if (this.compact || this.manualHidden) {
        if (!this.snapshot) {
          this.snapshot = this.wideLayout
            ? structuredClone(this.wideLayout)
            : this.api.toJSON();
          this.peeking = false;
          this.api.exitMaximizedGroup();
          this.api.updateOptions({ disableDnd: true });
        }
        this.collect();
        if (this.group) {
          const relocated =
            this.group.api.location.type !== "floating" || resized;
          if (relocated) this.placeOverlay();
          const visible = this.compact && this.peeking;
          if (relocated || this.group.api.isVisible !== visible)
            this.group.api.setVisible(visible);
        }
      } else if (this.snapshot) {
        const ids = this.api.panels.map((panel) => panel.id as PanelId);
        const saved = this.snapshot;
        this.snapshot = null;
        this.group = null;
        this.peeking = false;
        restoreDockLayout(this.api, saved);
        this.api.layout(this.width, this.height);
        for (const panel of [...this.api.panels])
          if (!ids.includes(panel.id as PanelId)) panel.api.close();
        for (const id of ids) addPanel(this.api, id, this.translate);
        for (const panel of this.api.panels)
          if (panelKind(panel.id) !== "browser" || !panel.api.title)
            panel.api.setTitle(panelTitle(panel.id, this.translate));
        this.api.getPanel(this.selected)?.api.setActive();
        this.api.updateOptions({ disableDnd: false });
      }
      if (!this.snapshot) {
        const conversation = this.api.getPanel("conversation")?.group;
        const sidebar = this.api.groups.find((group) => group !== conversation);
        if (
          this.api.groups.length === 2 &&
          conversation?.panels.length === 1 &&
          sidebar?.api.location.type === "grid" &&
          sidebar.api.width < 280
        )
          sidebar.api.setSize({ width: Math.min(360, this.api.width - 440) });
        this.wideLayout = this.api.toJSON();
      }
    } finally {
      this.applying = false;
    }
    const next = {
      compact: this.compact,
      open: this.snapshot ? this.compact && this.peeking : true,
      transient: !!this.snapshot,
    };
    if (
      Object.keys(next).some(
        (key) =>
          next[key as keyof InspectorState] !==
          this.state[key as keyof InspectorState],
      )
    ) {
      this.state = next;
      this.publish(next);
    }
  }

  private collect() {
    const tools = this.api.panels.filter(
      (panel) => panel.id !== "conversation",
    );
    if (!tools.length) return;
    if (!this.group || !this.api.groups.includes(this.group))
      this.group = this.api.addGroup({ direction: "right" });
    for (const panel of tools) {
      if (panel.group !== this.group) panel.api.moveTo({ group: this.group });
      // Keep transient content inside its group so hiding it also hides the
      // body. The always renderer uses an independent overlay that can retain
      // stale visible geometry after the floating group has been hidden.
      panel.api.setRenderer("onlyWhenVisible");
    }
    if (this.group.activePanel?.id !== this.selected)
      this.api.getPanel(this.selected)?.api.setActive();
    if (!this.peeking && this.api.activePanel?.id !== "conversation")
      this.api.getPanel("conversation")?.api.setActive();
  }

  private placeOverlay() {
    if (!this.group) return;
    const width = Math.max(180, Math.min(420, this.api.width - 24));
    this.api.addFloatingGroup(this.group, {
      x: Math.max(8, this.api.width - width - 8),
      y: 8,
      width,
      height: Math.max(90, this.api.height - 16),
    });
  }

  toggle() {
    if (!this.api.panels.some((panel) => panel.id !== "conversation")) {
      addPanel(this.api, "changes", this.translate);
      this.manualHidden = false;
      this.peeking = this.compact;
      this.sync();
      return;
    }
    if (this.compact) {
      this.peeking = !this.peeking;
    } else this.manualHidden = !this.manualHidden;
    this.sync();
  }

  close() {
    if (!this.snapshot || !this.peeking) return;
    this.peeking = false;
    this.sync();
  }

  reset(layout: SerializedDockview) {
    this.applying = true;
    this.selected = "changes";
    this.snapshot = null;
    this.wideLayout = null;
    this.group = null;
    this.manualHidden = false;
    this.peeking = false;
    this.api.exitMaximizedGroup();
    restoreDockLayout(this.api, layout);
    this.api.layout(
      this.width || this.api.width,
      this.height || this.api.height,
    );
    for (const panel of this.api.panels)
      if (panelKind(panel.id) !== "browser" || !panel.api.title)
        panel.api.setTitle(panelTitle(panel.id, this.translate));
    this.api.updateOptions({ disableDnd: false });
    this.applying = false;
    this.sync();
  }

  persistence(): PersistedDockLayout {
    return {
      layout: this.snapshot || this.api.toJSON(),
      openPanels: this.api.panels.map((panel) => panel.id as PanelId),
      activeInspector: this.selected,
    };
  }

  dispose() {
    this.disposed = true;
    this.selectionListener.dispose();
    for (const listener of this.panelListeners) listener.dispose();
    for (const listener of this.dimensionListeners.values()) listener.dispose();
  }
}
