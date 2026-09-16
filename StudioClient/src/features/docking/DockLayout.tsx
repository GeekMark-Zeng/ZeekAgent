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
function Panel({ api }: IDockviewPanelProps) {
  const content = useContext(ContentContext);
  return (
    <div className="studio-dock-content" data-panel={api.id}>
      {content[api.id as PanelId]}
    </div>
  );
}
const components = { studio: Panel };
const theme = {
  name: "studio",
  className: "dockview-theme-studio",
  gap: 4,
  dndPanelOverlay: "group" as const,
  dndTabIndicator: "line" as const,
};

function Tab({ api, tabLocation }: IDockviewPanelHeaderProps) {
  const t = useTranslation();
  const title = t(panelTitles[api.id as PanelId]);
  return (
    <div
      className="studio-dock-tab"
      data-dock-tab={api.id}
      data-tooltip={
        tabLocation === "header"
          ? t("Drag to dock. Shift-drag to float.")
          : undefined
      }
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") api.setActive();
      }}
    >
      <Glyph
        name={panelIcons[api.id as PanelId]}
        size={16}
        className="studio-dock-tab-icon"
      />
      <span>{title}</span>
      {api.id !== "conversation" && (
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
  if (!activePanel) return null;
  const id = activePanel.id as PanelId;
  return (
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
          const target = api.groups.find((item) => item.id === value.slice(6));
          api.exitMaximizedGroup();
          if (target) activePanel.api.moveTo({ group: target });
        } else movePanel(api, id, value as DockDestination);
      }}
    />
  );
}

export function DockLayout({
  panels,
  toolbar,
  controller,
}: {
  panels: Record<PanelId, ReactNode>;
  toolbar: ReactNode;
  controller: RefObject<DockviewApi | null>;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const [api, setApi] = useState<DockviewApi | null>(null);
  const floatingDrag = useFloatingDrag(api);
  const defaults = useRef<SerializedDockview | null>(null);
  const cleanup = useRef<() => void>(() => {});
  const ready = ({ api: next }: DockviewReadyEvent) => {
    controller.current = next;
    defaults.current = defaultLayout(next, t);
    restoreLayout(next, defaults.current, t);
    const save = () => saveLayout(next);
    const listener = next.onDidLayoutChange(save);
    window.addEventListener("pagehide", save);
    cleanup.current = () => {
      listener.dispose();
      window.removeEventListener("pagehide", save);
      controller.current = null;
    };
    setApi(next);
  };
  useEffect(() => () => cleanup.current(), []);
  useEffect(() => {
    for (const panel of api?.panels || [])
      panel.api.setTitle(t(panelTitles[panel.id as PanelId]));
  }, [api, preferences.language]);
  return (
    <ContentContext.Provider value={panels}>
      <div className="session-toolbar dock-toolbar">
        {toolbar}
        <MenuSelect
          label="Panel layout"
          value=""
          icon="sidebar"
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
              api.exitMaximizedGroup();
              api.fromJSON(defaults.current, { reuseExistingPanels: true });
              for (const panel of api.panels)
                panel.api.setTitle(t(panelTitles[panel.id as PanelId]));
            } else showPanel(api, value as PanelId, t);
          }}
        />
      </div>
      <div
        className="studio-dock"
        aria-label={t("Panel layout")}
        onPointerDownCapture={floatingDrag}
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
            groupRestored: (title) => `${t("Restore panel size")}: ${title}`,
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
    </ContentContext.Provider>
  );
}
