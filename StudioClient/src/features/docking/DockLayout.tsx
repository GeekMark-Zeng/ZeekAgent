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
import { useConversationHeader } from "./use-conversation-header";
import { PanelVisibility } from "./panel-visibility";
import {
  ResponsiveInspector,
  type InspectorState,
} from "./responsive-inspector";
import {
  panelTitles,
  panelIcons,
  panelIds,
  defaultLayout,
  restoreLayout,
  saveLayout,
  showPanel,
  movePanel,
  type PanelId,
  type DockDestination,
} from "./layout";

const ContentContext = createContext<Partial<Record<PanelId, ReactNode>>>({});
const InspectorContext = createContext({ transient: false, close: () => {} });
const ConversationHeaderContext = createContext<{
  selectMain?: () => void;
  mainSelected: boolean;
}>({ mainSelected: true });
function Panel({ api }: IDockviewPanelProps) {
  const content = useContext(ContentContext);
  const [visible, setVisible] = useState(api.isVisible);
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
        {content[api.id as PanelId]}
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

function Tab({ api, tabLocation }: IDockviewPanelHeaderProps) {
  const t = useTranslation();
  const { transient } = useContext(InspectorContext);
  const conversation = useContext(ConversationHeaderContext);
  const title = t(panelTitles[api.id as PanelId]);
  return (
    <div
      className="studio-dock-tab"
      data-dock-tab={api.id}
      data-main-selected={
        api.id === "conversation" ? conversation.mainSelected : undefined
      }
      onClick={api.id === "conversation" ? conversation.selectMain : undefined}
      data-tooltip={
        tabLocation === "header"
          ? t("Drag to dock. Shift-drag to float.")
          : undefined
      }
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          api.setActive();
          if (api.id === "conversation") conversation.selectMain?.();
        }
      }}
    >
      <Glyph
        name={panelIcons[api.id as PanelId]}
        size={16}
        className="studio-dock-tab-icon"
      />
      <span>{title}</span>
      {api.id !== "conversation" && !transient && (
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

function HeaderActions({
  containerApi: api,
  activePanel,
  group,
}: IDockviewHeaderActionsProps) {
  const t = useTranslation();
  const inspector = useContext(InspectorContext);
  if (!activePanel) return null;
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
    <div
      className={`dock-header-actions ${id === "conversation" ? "conversation-header-actions" : ""}`}
    >
      {id === "conversation" && <div className="conversation-tabs-slot" />}
      <MenuSelect
        label="Panel actions"
        value=""
        icon="more"
        className="dock-icon-menu"
        hint="Drag to dock. Shift-drag to float."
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
              (target) => target.id !== group.id && target.panels.length > 0,
            )
            .map((target) => ({
              value: `merge:${target.id}`,
              label: `${t("Merge with")}: ${target.panels.map((panel) => t(panelTitles[panel.id as PanelId])).join(" / ")}`,
              icon: mergePanelIcon(target.panels[0].id as PanelId),
            })),
          {
            value: "close",
            label: t("Close panel"),
            icon: menuControlIcons.close,
            disabled: id === "conversation",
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
            if (target) activePanel.api.moveTo({ group: target });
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
  onConversationHeader,
  onSelectConversation,
  conversationSelected = true,
}: {
  panels: Record<PanelId, ReactNode>;
  toolbar: ReactNode;
  controller: RefObject<DockviewApi | null>;
  onConversationHeader?: (target: HTMLDivElement | null) => void;
  onSelectConversation?: () => void;
  conversationSelected?: boolean;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const root = useRef<HTMLDivElement>(null);
  useOverflowMenuSurface(root);
  useConversationHeader(root, onConversationHeader);
  const [api, setApi] = useState<DockviewApi | null>(null);
  const responsive = useRef<ResponsiveInspector | null>(null);
  const translator = useRef(t);
  translator.current = t;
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
    window.addEventListener("pagehide", save);
    cleanup.current = () => {
      listener.dispose();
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
      panel.api.setTitle(t(panelTitles[panel.id as PanelId]));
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
    <ConversationHeaderContext.Provider
      value={{
        selectMain: onSelectConversation,
        mainSelected: conversationSelected,
      }}
    >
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
              hint="Drag to dock. Shift-drag to float."
              options={[
                ...panelIds.map((id) => ({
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
                } else showPanel(api, value as PanelId, t);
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
              rightHeaderActionsComponent={HeaderActions}
              defaultRenderer="always"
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
    </ConversationHeaderContext.Provider>
  );
}
