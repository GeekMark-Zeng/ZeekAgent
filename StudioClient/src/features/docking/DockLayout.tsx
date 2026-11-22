import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from "react";
import {
  DockviewReact,
  type DockviewApi,
  type DockviewPanelApi,
  type DockviewReadyEvent,
  type IDockviewPanelProps,
  type IDockviewPanelHeaderProps,
  type IDockviewHeaderActionsProps,
  type SerializedDockview,
} from "dockview-react";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { Glyph, IconButton } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import {
  dockDirectionIcons,
  menuControlIcons,
  mergePanelIcon,
} from "../shared/menu-control-icons";
import { useFloatingDrag } from "./useFloatingDrag";
import { useOverflowMenuSurface } from "./use-overflow-menu-surface";
import { useActiveTabVisibility } from "./use-active-tab-visibility";
import { useTabStripCapacity } from "./use-tab-strip-capacity";
import { useAgentBrowserTabs } from "../browser/agent-browser-tabs";
import { protectSessionGroup } from "./fixed-session";
import { PanelVisibility } from "./panel-visibility";
import { TabChooser } from "./TabChooser";
import {
  ResponsiveInspector,
  type InspectorState,
} from "./responsive-inspector";
import {
  panelTitles,
  panelDescriptions,
  panelIcons,
  panelIds,
  panelKind,
  panelTitle,
  addBrowserTab,
  openTabChooser,
  hasRoomForTab,
  defaultLayout,
  restoreLayout,
  saveLayout,
  showPanel,
  movePanel,
  type PanelId,
  type PanelKind,
  type DockDestination,
} from "./layout";
import { isBrowserTabId } from "../../../desktop/browser/tab-contract";

type PanelContent = ReactNode | ((api: DockviewPanelApi) => ReactNode);
const ContentContext = createContext<Partial<Record<PanelKind, PanelContent>>>(
  {},
);
const InspectorContext = createContext({ transient: false, close: () => {} });
const SessionHeaderContext = createContext<ReactNode>(null);
function Panel({ api, containerApi }: IDockviewPanelProps) {
  const content = useContext(ContentContext);
  const header = useContext(SessionHeaderContext);
  const t = useTranslation();
  const [visible, setVisible] = useState(api.isVisible);
  const entry = content[panelKind(api.id)!];
  useEffect(() => {
    setVisible(api.isVisible);
    const listener = api.onDidVisibilityChange((event) =>
      setVisible(event.isVisible),
    );
    return () => listener.dispose();
  }, [api]);
  return (
    <PanelVisibility.Provider value={visible}>
      <div className="studio-dock-content" data-panel={api.id}>
        {api.id === "conversation" && (
          <header className="session-panel-header">
            {header || <h2>{t("Main session")}</h2>}
          </header>
        )}
        {panelKind(api.id) === "picker" ? (
          <TabChooser api={containerApi} id={api.id} />
        ) : typeof entry === "function" ? (
          entry(api)
        ) : (
          entry
        )}
      </div>
    </PanelVisibility.Provider>
  );
}
const components = { studio: Panel };
const theme = {
  name: "studio",
  className: "dockview-theme-studio",
  // Keep the native overlay sash without allocating a visible gutter.
  gap: 0,
  dndPanelOverlay: "group" as const,
  dndTabIndicator: "line" as const,
};

function TabLabel({ title }: { title: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const label = ref.current;
    if (!label) return;
    const measure = () =>
      label.toggleAttribute(
        "data-overflow",
        label.scrollWidth > label.clientWidth,
      );
    const observer = new ResizeObserver(measure);
    observer.observe(label);
    measure();
    return () => observer.disconnect();
  }, [title]);
  return <span ref={ref}>{title}</span>;
}

function Tab({ api, tabLocation }: IDockviewPanelHeaderProps) {
  const t = useTranslation();
  const { transient } = useContext(InspectorContext);
  const [customTitle, setCustomTitle] = useState(api.title);
  const ref = useRef<HTMLDivElement>(null);
  const [url, setUrl] = useState<string>(api.getParameters().browserUrl || "");
  useActiveTabVisibility(ref, api);
  useEffect(() => {
    const listener = api.onDidParametersChange((params) =>
      setUrl(params.browserUrl || ""),
    );
    return () => listener.dispose();
  }, [api]);
  useEffect(() => {
    setCustomTitle(api.title);
    const listener = api.onDidTitleChange((event) =>
      setCustomTitle(event.title),
    );
    return () => listener.dispose();
  }, [api]);
  if (api.id === "conversation") return null;
  const title =
    panelKind(api.id) === "browser"
      ? customTitle || panelTitle(api.id, t)
      : panelTitle(api.id, t);
  return (
    <div
      ref={ref}
      className="studio-dock-tab"
      data-dock-tab={api.id}
      data-tooltip={tabLocation === "header" ? title : undefined}
      data-tooltip-description={
        tabLocation === "header"
          ? url || t(panelDescriptions[panelKind(api.id)!])
          : undefined
      }
      aria-describedby={tabLocation === "header" ? "zeek-tooltip" : undefined}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          api.setActive();
        }
      }}
    >
      <Glyph
        name={panelIcons[panelKind(api.id)!]}
        size={16}
        className="studio-dock-tab-icon"
      />
      <TabLabel title={title} />
      {!transient && (
        <IconButton
          icon="close"
          label={`${t("Close panel")}: ${title}`}
          onPointerDown={(event) => event.stopPropagation()}
          onKeyDown={(event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            event.stopPropagation();
            event.currentTarget.click();
          }}
          onClick={(event) => {
            event.preventDefault();
            // Let Dockview dismiss the overflow menu without activating its row.
            if (tabLocation !== "headerOverflow") event.stopPropagation();
            api.close();
          }}
        />
      )}
    </div>
  );
}

function AddTab({
  containerApi,
  group,
  activePanel,
}: IDockviewHeaderActionsProps) {
  const t = useTranslation();
  const enabled =
    !!activePanel && !group.panels.some((panel) => panel.id === "conversation");
  const anchor = useTabStripCapacity(group.id, enabled);
  if (!enabled) return null;
  return (
    <div ref={anchor} className="dock-add-tab-anchor">
      <IconButton
        className="icon-button dock-add-tab"
        icon="plus"
        label="Add tab"
        disabled={!hasRoomForTab(containerApi)}
        onClick={() => openTabChooser(containerApi, group, t)}
      />
    </div>
  );
}

function HeaderActions({
  containerApi: api,
  activePanel,
  group,
}: IDockviewHeaderActionsProps) {
  const t = useTranslation();
  const inspector = useContext(InspectorContext);
  if (!activePanel || activePanel.id === "conversation") return null;
  if (inspector.transient && activePanel.id !== "conversation")
    return (
      <IconButton
        icon="close"
        label="Close inspector"
        onClick={inspector.close}
      />
    );
  const id = activePanel.id as PanelId;
  return (
    <div className="dock-header-actions">
      <MenuSelect
        label="Panel actions"
        value=""
        icon="more"
        className="dock-icon-menu"
        options={[
          ...(["left", "right", "top", "bottom"] as const).map((value) => ({
            value,
            label: t(`Dock ${value}`),
            icon: dockDirectionIcons[value],
          })),
          {
            value: "float",
            label: t("Float panel"),
            icon: menuControlIcons.float,
          },
          {
            value: "maximize",
            label: t(
              api.hasMaximizedGroup() ? "Restore panel size" : "Maximize panel",
            ),
            icon: api.hasMaximizedGroup()
              ? menuControlIcons.restore
              : menuControlIcons.maximize,
            disabled: activePanel.api.location.type !== "grid",
          },
          ...api.groups
            .filter(
              (target) =>
                target.id !== group.id &&
                target.panels.length > 0 &&
                !target.panels.some((panel) => panel.id === "conversation"),
            )
            .map((target) => ({
              value: `merge:${target.id}`,
              label: `${t("Merge with")}: ${target.panels
                .map((panel) => panel.api.title || panelTitle(panel.id, t))
                .join(" / ")}`,
              icon: mergePanelIcon(target.panels[0].id as PanelId),
            })),
          {
            value: "close",
            label: t("Close panel"),
            icon: menuControlIcons.close,
          },
        ]}
        onChange={(value) => {
          if (value === "close") activePanel.api.close();
          else if (value === "maximize") {
            if (api.hasMaximizedGroup()) api.exitMaximizedGroup();
            else activePanel.api.maximize();
          } else if (value.startsWith("merge:")) {
            const target = api.groups.find(
              (item) => item.id === value.slice(6),
            );
            api.exitMaximizedGroup();
            if (
              target &&
              !target.panels.some((panel) => panel.id === "conversation")
            )
              activePanel.api.moveTo({ group: target });
          } else movePanel(api, id, value as DockDestination);
        }}
      />
    </div>
  );
}

export function DockLayout({
  panels,
  toolbar,
  controller,
  sessionHeader,
  sessionId = "",
  panelRequest,
}: {
  panels: Record<(typeof panelIds)[number], PanelContent> &
    Partial<Record<"files" | "verification", PanelContent>>;
  toolbar: ReactNode;
  controller: RefObject<DockviewApi | null>;
  sessionHeader?: ReactNode;
  sessionId?: string;
  panelRequest?: { id: PanelId };
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const root = useRef<HTMLDivElement>(null);
  useOverflowMenuSurface(root);
  const [api, setApi] = useState<DockviewApi | null>(null);
  const showBrowser = useAgentBrowserTabs(api, sessionId, t, panelRequest?.id);
  const responsive = useRef<ResponsiveInspector | null>(null);
  const translator = useRef(t);
  translator.current = t;
  useEffect(() => {
    if (api && panelRequest)
      showPanel(api, panelRequest.id, translator.current);
  }, [api, panelRequest]);
  const [inspector, setInspector] = useState<InspectorState>({
    compact: false,
    open: true,
    transient: false,
  });
  const floatingDrag = useFloatingDrag(api);
  const defaults = useRef<SerializedDockview | null>(null);
  const cleanup = useRef<() => void>(() => {});
  const ready = ({ api: next }: DockviewReadyEvent) => {
    controller.current = next;
    defaults.current = defaultLayout(next, t);
    restoreLayout(next, defaults.current, t);
    const releaseSession = protectSessionGroup(next);
    const sidebar = new ResponsiveInspector(
      next,
      (value) => translator.current(value),
      setInspector,
    );
    responsive.current = sidebar;
    const save = () => {
      sidebar.sync();
      saveLayout(next, sidebar.persistence());
    };
    const listener = next.onDidLayoutChange(save);
    const removed = next.onDidRemovePanel((panel) => {
      if (!isBrowserTabId(panel.id)) return;
      const id = panel.id;
      // Responsive restoration may briefly detach a panel before reusing it.
      queueMicrotask(() => {
        if (!next.getPanel(id))
          void window.zeekDesktop?.browsing
            ?.request({ action: "close", id })
            .catch(() => {});
      });
    });
    const opened = window.zeekDesktop?.browsing?.onOpened((id) => {
      addBrowserTab(next, translator.current, id);
    });
    window.addEventListener("pagehide", save);
    cleanup.current = () => {
      listener.dispose();
      removed.dispose();
      opened?.();
      releaseSession();
      sidebar.dispose();
      window.removeEventListener("pagehide", save);
      controller.current = null;
      responsive.current = null;
    };
    setApi(next);
  };
  useEffect(() => () => cleanup.current(), []);
  useEffect(() => {
    for (const panel of api?.panels || [])
      if (panelKind(panel.id) !== "browser")
        panel.api.setTitle(panelTitle(panel.id, t));
  }, [api, preferences.language]);
  useEffect(() => {
    if (!inspector.compact || !inspector.open) return;
    const outside = (event: PointerEvent) => {
      if (
        event.target instanceof Element &&
        !event.target.closest(
          ".dv-resize-container, .inspector-toggle, .menu-select-popover, .dv-tabs-overflow-container",
        )
      )
        responsive.current?.close();
    };
    const escape = (event: KeyboardEvent) => {
      if (
        event.key === "Escape" &&
        !event.defaultPrevented &&
        !document.querySelector('[aria-modal="true"]')
      ) {
        responsive.current?.close();
        document.querySelector<HTMLButtonElement>(".inspector-toggle")?.focus();
      }
    };
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("keydown", escape);
    };
  }, [inspector.compact, inspector.open]);
  return (
    <SessionHeaderContext.Provider value={sessionHeader}>
      <ContentContext.Provider value={panels}>
        <InspectorContext.Provider
          value={{
            transient: inspector.transient,
            close: () => responsive.current?.close(),
          }}
        >
          <div className="session-toolbar dock-toolbar">
            {toolbar}
            <IconButton
              className="icon-button inspector-toggle"
              icon="sidebar"
              label="Toggle inspector"
              aria-expanded={inspector.open}
              iconWeight={inspector.open ? "fill" : "regular"}
              disabled={!api}
              onClick={() => responsive.current?.toggle()}
            />
            <MenuSelect
              label="Panel layout"
              value=""
              icon="layout"
              className="dock-icon-menu"
              disabled={!api}
              options={[
                ...([...panelIds, "verification"] as const)
                  .filter((id) => id !== "conversation")
                  .map((id) => ({
                    value: id,
                    label: t(panelTitles[id]),
                    icon: panelIcons[id],
                  })),
                {
                  value: "reset",
                  label: t("Restore default layout"),
                  icon: menuControlIcons.reset,
                },
              ]}
              onChange={(value) => {
                if (!api) return;
                if (value === "reset" && defaults.current) {
                  responsive.current?.reset(defaults.current);
                } else if (value === "browser") showBrowser();
                else showPanel(api, value as PanelId, t);
              }}
            />
          </div>
          <div
            ref={root}
            className={`studio-dock ${inspector.transient ? "inspector-collapsed" : ""}`}
            aria-label={t("Panel layout")}
            onPointerDownCapture={
              inspector.transient ? undefined : floatingDrag
            }
          >
            <DockviewReact
              components={components}
              onReady={ready}
              theme={theme}
              defaultTabComponent={Tab}
              leftHeaderActionsComponent={AddTab}
              rightHeaderActionsComponent={HeaderActions}
              defaultRenderer="always"
              scrollbars="native"
              messages={{
                panelOpened: (title) => `${t("Opened panel")}: ${title}`,
                panelClosed: (title) => `${t("Closed panel")}: ${title}`,
                groupMaximized: (title) => `${t("Maximize panel")}: ${title}`,
                groupRestored: (title) =>
                  `${t("Restore panel size")}: ${title}`,
                groupFloated: (title) => `${t("Float panel")}: ${title}`,
                groupDocked: (title) => `${t("Docked panel")}: ${title}`,
                closeTab: (title) => `${t("Close panel")}: ${title}`,
                closeTabPlain: () => t("Close panel"),
              }}
              dndStrategy="pointer"
              floatingGroupBounds="boundedWithinViewport"
              noPanelsOverlay="emptyGroup"
              disableAutoResizing={false}
            />
          </div>
        </InspectorContext.Provider>
      </ContentContext.Provider>
    </SessionHeaderContext.Provider>
  );
}
