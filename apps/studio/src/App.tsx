import { lazy, Suspense, useEffect, useState } from "react";
import { useClient, type Page } from "./state/client-context";
import { useCurrentSession } from "./state/queries";
import { nameOf } from "../../../packages/client-core/records";
import { usePreferences } from "./preferences";
import { Localized, useTranslation } from "../../../packages/design-system/i18n";
import { Button, Glyph, IconButton, type IconName } from "../../../packages/design-system/ui";
import { SessionNavigation } from "./features/conversation/SessionNavigation";
import { ConversationPage } from "./features/conversation/ConversationPage";
import { ResourceLibrary } from "./features/shared/ResourceLibrary";
import { SettingsNavigation } from "./features/settings/SettingsNavigation";
import {
  SettingsScopeHeading,
  userSettingsTarget,
} from "./features/settings/SettingsScope";
import {
  settingsSearchId,
  type SettingsCategory,
} from "./features/settings/settings-navigation";
import { ActivityPage } from "./features/activity/ActivityPage";
import { useNoticeCounts } from "./features/hyperagent/coordination-notices";
import { ConnectionDialog } from "./features/shared/ConnectionDialog";
import { useWorkspaceChoices } from "./features/workspaces/use-workspace-choices";
import { useRecentWorkspace } from "./features/workspaces/use-recent-workspace";
import { CurrentWorkspace } from "./features/workspaces/CurrentWorkspace";
import { WindowControls } from "./WindowControls";
import { desktopAvailable } from "../../../packages/desktop-bridge/channel-client";
import { resourceUnavailable } from "../../../packages/client-core/resource-errors";
import { ViewErrorBoundary } from "./ViewErrorBoundary";
import { useResponsiveExplorer } from "./layout/use-responsive-explorer";
import { ResizableExplorer } from "./layout/ResizableExplorer";
import { useTheme } from "./use-theme";

// Keep settings, the coordination console and the generated request validators off the chat startup path.
const SettingsPage = lazy(() =>
  import("./features/settings/SettingsPage").then(module => ({ default: module.SettingsPage })),
);
const HistoryReview = lazy(() => import("./features/history/HistoryReview"));
const HyperAgentPage = lazy(() =>
  import("./features/hyperagent/HyperAgentPage").then(module => ({ default: module.HyperAgentPage })),
);
const ActionDialog = lazy(() =>
  import("./features/shared/ActionDialog").then(module => ({ default: module.ActionDialog })),
);
const WorkflowPage = lazy(() =>
  import("./features/workflows/WorkflowPage").then((module) => ({
    default: module.WorkflowPage,
  })),
);
const resourceNav: [Page, IconName, string][] = [
  ["agents", "users", "Agents"],
  ["skills", "book", "Skills"],
  ["mcp", "plug", "MCP servers"],
  ["plugins", "puzzle", "Plugins"],
  ["memories", "brain", "Memory entries"],
];
const rail: [Page, IconName, string][] = [
  ["hyperagent", "hyperAgent", "HyperAgent"],
  ["sessions", "sessions", "Sessions"],
  ["workflows", "tree", "Workflows"],
  ["agents", "book", "Library"],
  ["activity", "activity", "Activity"],
];
export default function App() {
  const { profileAccess, api, notice } = useClient();
  if (profileAccess !== "history" && profileAccess !== "checking") return <LiveStudio />;
  const pending = (
    <div className="app desktop-window" aria-busy>
      <header className="topbar" data-desktop-drag-region>
        <span className="topbar-spacer" />
        <WindowControls onError={notice} />
      </header>
    </div>
  );
  return profileAccess === "checking" ? pending : (
    <Suspense fallback={pending}><HistoryReview key={api.connectionGeneration} /></Suspense>
  );
}

function LiveStudio() {
  const client = useClient();
  const t = useTranslation();
  const notices = useNoticeCounts();
  const {
    page,
    navigate,
    selectedSessionId,
    workspaceId,
    selectWorkspace,
    draftKey,
    startSessionDraft,
    openAction,
    notice,
  } = client;
  const { preferences, updatePreferences } = usePreferences();
  const {
    theme,
    preference: themePreference,
    setPreference: setTheme,
  } = useTheme();
  const settingsActive = page === "settings";
  const coordinationActive = page === "hyperagent";
  const explorer = useResponsiveExplorer({ fixedOpen: settingsActive });
  const [settingsCategory, setSettingsCategory] =
    useState<SettingsCategory>("General");
  const [settingsQuery, setSettingsQuery] = useState("");
  const [settingsTarget, setSettingsTarget] = useState(userSettingsTarget);
  const [settingsDirty, setSettingsDirty] = useState(false);
  useEffect(explorer.closeOverlay, [
    page,
    selectedSessionId,
    draftKey,
    explorer.closeOverlay,
  ]);
  const workspaces = useWorkspaceChoices(workspaceId, !coordinationActive);
  const recentWorkspaceId = useRecentWorkspace(
    workspaces.rows,
    !coordinationActive,
  );
  useEffect(() => {
    if (
      !coordinationActive &&
      workspaceId &&
      resourceUnavailable(workspaces.selectedError)
    )
      selectWorkspace("");
  }, [coordinationActive, workspaceId, workspaces.selectedError]);
  const session = useCurrentSession(page === "sessions");
  const libraryActive = resourceNav.some(([key]) => key === page);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "k") {
        event.preventDefault();
        if (page === "settings") {
          document.getElementById(settingsSearchId)?.focus();
          return;
        }
        openAction({ operation: "searchMessages" });
      }
      if (event.key === "Escape") {
        explorer.closeOverlay();
        client.closeDialog();
        client.setShowConnection(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [workspaceId, page]);
  const sessionTitle = page === "sessions" && selectedSessionId ? nameOf(session.row) : "";
  const heading = (
    <div className="breadcrumb">
      <CurrentWorkspace workspaces={workspaces.rows} />
      <span className="slash" data-header-content>
        /
      </span>
      <strong
        data-no-i18n={!!sessionTitle}
        data-tooltip={sessionTitle || undefined}
        data-header-content
      >
        {page === "sessions"
          ? sessionTitle || "New session"
          : page === "settings"
            ? "Settings"
            : resourceNav.find(([key]) => key === page)?.[2] ||
              (page === "workflows" ? "Workflows" : "Activity")}
      </strong>
    </div>
  );
  const explorerClass = settingsActive
    ? "settings-active"
    : coordinationActive || explorer.compact || !explorer.visible
      ? "explorer-hidden"
      : "";
  return (
    <Localized>
      <div
        className={`app ${desktopAvailable() ? "desktop-window" : ""} ${explorerClass}`}
      >
        <header className="topbar" data-desktop-drag-region>
          <div className="frame-actions" data-desktop-drag-region="false">
            <button
              className="brand-mark"
              aria-label="ZeekAgent home"
              data-tooltip="ZeekAgent home"
              onClick={() => navigate("sessions")}
            >
              <Glyph name="logo" size={32} />
              <span data-no-i18n>ZeekAgent</span>
            </button>
            {!settingsActive && !coordinationActive && (
              <IconButton
                icon="sidebar"
                label="Toggle session explorer"
                aria-expanded={explorer.visible}
                iconWeight={explorer.visible ? "fill" : "regular"}
                aria-controls="session-explorer"
                onClick={explorer.toggle}
              />
            )}
          </div>
          <span className="topbar-spacer" />
          <WindowControls onError={notice} />
        </header>
        <nav className="rail" aria-label="Main navigation">
          {rail.map(([key, icon, label]) => {
            const active = page === key || (key === "agents" && libraryActive);
            return (
              <button
                key={key}
                className={`rail-link ${active ? "active" : ""}`}
                aria-current={active ? "page" : undefined}
                aria-label={label}
                data-unread={key === "hyperagent" && notices.reminders > 0}
                aria-description={key === "hyperagent" && notices.unread
                  ? t("{count} unread").replace("{count}", String(notices.unread)) : undefined}
                data-tooltip={label}
                onClick={() => navigate(key)}
              >
                <Glyph
                  name={icon}
                  size={22}
                  weight={active ? "fill" : "regular"}
                />
                <span>{label}</span>
              </button>
            );
          })}
          <div className="rail-bottom">
            <IconButton
              icon="language"
              label={
                preferences.language === "en"
                  ? "Switch to Chinese"
                  : "Switch to English"
              }
              onClick={() =>
                updatePreferences({
                  language: preferences.language === "en" ? "zh-CN" : "en",
                })
              }
            />
            <IconButton
              icon={theme === "dark" ? "sun" : "moon"}
              label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            />
            <button
              className={`rail-link ${page === "settings" ? "active" : ""}`}
              aria-current={settingsActive ? "page" : undefined}
              aria-label="Settings"
              data-tooltip="Settings"
              onClick={() => navigate("settings")}
            >
              <Glyph
                name="settings"
                size={22}
                weight={settingsActive ? "fill" : "regular"}
              />
              <span>Settings</span>
            </button>
          </div>
        </nav>
        <div className="workspace-frame">
          {!settingsActive && !coordinationActive && explorer.overlay && (
            <button
              className="explorer-backdrop"
              aria-label="Close session explorer"
              onClick={explorer.closeOverlay}
            />
          )}
          {!coordinationActive && (
            <ResizableExplorer
              visible={explorer.visible}
              overlay={explorer.overlay}
              sizing={explorer.sizing}
            >
              {settingsActive ? (
                <SettingsNavigation
                  target={settingsTarget}
                  onTargetChange={setSettingsTarget}
                  preferredWorkspace={workspaceId || recentWorkspaceId}
                  scopeLocked={settingsDirty}
                  category={settingsCategory}
                  onSelect={setSettingsCategory}
                  query={settingsQuery}
                  onQueryChange={setSettingsQuery}
                />
              ) : (
                <>
                  <div className="explorer-heading">
                    <span>{libraryActive ? "Library" : "Sessions"}</span>
                    <IconButton
                      icon="search"
                      label="Search sessions"
                      onClick={() =>
                        openAction({ operation: "searchMessages" })
                      }
                    />
                  </div>
                  <Button
                    icon="newSession"
                    iconOnly={false}
                    className="new-session"
                    onClick={() => startSessionDraft(recentWorkspaceId)}
                    disabled={
                      client.connected &&
                      !workspaces.loaded &&
                      !workspaces.error &&
                      !workspaces.rows.length
                    }
                  >
                    New session
                  </Button>
                  {libraryActive ? (
                    <>
                      {resourceNav.map(([key, icon, label]) => (
                        <button
                          key={key}
                          className={`explorer-nav ${page === key ? "selected" : ""}`}
                          onClick={() => navigate(key)}
                        >
                          <Glyph name={icon} />
                          {label}
                        </button>
                      ))}
                      <div className="explorer-note">
                        <Glyph name="shield" />
                        Project definitions override user and built-in sources.
                        Permissions still apply.
                      </div>
                    </>
                  ) : (
                    <SessionNavigation workspaces={workspaces.rows} />
                  )}
                </>
              )}
            </ResizableExplorer>
          )}
          <main className="main-shell">
            <div className="page-content">
              {page !== "sessions" && !coordinationActive && (
                <div className="page-breadcrumb">
                  {page === "settings" ? (
                    <SettingsScopeHeading target={settingsTarget} />
                  ) : (
                    heading
                  )}
                </div>
              )}
              <div className="page-body">
                <ViewErrorBoundary
                  resetKey={`${page}:${selectedSessionId}:${draftKey}`}
                >
                  <Suspense fallback={<p className="empty" role="status">{t("Loading…")}</p>}>
                    {page === "sessions" ? (
                      <ConversationPage heading={heading} draftKey={draftKey} />
                    ) : page === "hyperagent" ? (
                      <HyperAgentPage openUserSettings={() => {
                        setSettingsTarget(userSettingsTarget);
                        setSettingsCategory("General");
                        setSettingsQuery("");
                        navigate("settings");
                      }} />
                    ) : page === "settings" ? (
                      <SettingsPage
                        target={settingsTarget}
                        onTargetChange={setSettingsTarget}
                        onDirtyChange={setSettingsDirty}
                        theme={themePreference}
                        setTheme={setTheme}
                        category={settingsCategory}
                        searchQuery={settingsQuery}
                      />
                    ) : page === "workflows" ? (
                      <WorkflowPage />
                    ) : page === "activity" ? (
                      <ActivityPage />
                    ) : (
                      <ResourceLibrary kind={page} key={page} />
                    )}
                  </Suspense>
                </ViewErrorBoundary>
              </div>
            </div>
          </main>
        </div>
        {client.dialog && <ViewErrorBoundary resetKey={client.dialog.operation}>
          <Suspense fallback={<div className="modal-backdrop" role="status">{t("Loading…")}</div>}>
            <ActionDialog />
          </Suspense>
        </ViewErrorBoundary>}
        {client.showConnection && <ConnectionDialog />}
      </div>
    </Localized>
  );
}
