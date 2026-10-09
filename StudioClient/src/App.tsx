import { lazy, Suspense, useEffect, useState } from "react";
import { useClient, type Page } from "./state/client-context";
import { useCurrentSession, useQuery } from "./state/queries";
import { nameOf, record, text } from "./state/records";
import { usePreferences } from "./preferences";
import { Localized } from "./i18n";
import { Button, Glyph, IconButton, type IconName } from "./ui";
import { SessionNavigation } from "./features/conversation/SessionNavigation";
import { ConversationPage } from "./features/conversation/ConversationPage";
import { ResourceLibrary } from "./features/shared/ResourceLibrary";
import { SettingsPage } from "./features/settings/SettingsPage";
import { ActivityPage } from "./features/activity/ActivityPage";
import { ActionDialog } from "./features/shared/ActionDialog";
import { ConnectionDialog } from "./features/shared/ConnectionDialog";
import { OperationMenu } from "./features/shared/OperationMenu";
import { OpenWorkspaceButton } from "./features/workspaces/OpenWorkspaceButton";
import { useWorkspaceChoices } from "./features/workspaces/use-workspace-choices";
import { WorkspacePicker } from "./features/workspaces/WorkspacePicker";
import { CurrentWorkspace } from "./features/workspaces/CurrentWorkspace";
import { directoryLabel } from "./features/workspaces/use-workspace-availability";
import { LoadMore } from "./features/shared/LoadMore";
import { WindowControls } from "./WindowControls";
import { desktopAvailable } from "./bridge/channel-client";
import { resourceUnavailable } from "./state/resource-errors";
import { ViewErrorBoundary } from "./ViewErrorBoundary";
import { useResponsiveExplorer } from "./layout/use-responsive-explorer";
import { ResizableExplorer } from "./layout/ResizableExplorer";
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
  ["sessions", "sessions", "Sessions"],
  ["workflows", "tree", "Workflows"],
  ["agents", "book", "Library"],
  ["activity", "activity", "Activity"],
];
export default function App() {
  const client = useClient();
  const {
    api,
    page,
    navigate,
    selectedSessionId,
    selectSession,
    workspaceId,
    selectWorkspace,
    openAction,
    notice,
  } = client;
  const { preferences, updatePreferences } = usePreferences();
  const [theme, setTheme] = useState(
    () => localStorage.getItem("zeek-studio-theme") || "dark",
  );
  const explorer = useResponsiveExplorer();
  const [draftKey, setDraftKey] = useState(() => crypto.randomUUID());
  useEffect(explorer.closeOverlay, [
    page,
    selectedSessionId,
    draftKey,
    explorer.closeOverlay,
  ]);
  const workspaces = useWorkspaceChoices(workspaceId);
  useEffect(() => {
    if (workspaceId && resourceUnavailable(workspaces.selectedError))
      selectWorkspace("");
  }, [workspaceId, workspaces.selectedError]);
  const session = useCurrentSession();
  const context = useQuery(
    "getSessionContext",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId,
  );
  const libraryActive = resourceNav.some(([key]) => key === page);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("zeek-studio-theme", theme);
  }, [theme]);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "k") {
        event.preventDefault();
        openAction({
          operation: "searchMessages",
          options: { query: workspaceId ? { workspace_id: workspaceId } : {} },
        });
      }
      if (event.key === "Escape") {
        explorer.closeOverlay();
        client.closeDialog();
        client.setShowConnection(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [workspaceId]);
  const newSession = () => {
    setDraftKey(crypto.randomUUID());
    selectSession("");
    navigate("sessions");
  };
  return (
    <Localized>
      <div
        className={`app ${desktopAvailable() ? "desktop-window" : ""} ${explorer.compact || !explorer.visible ? "explorer-hidden" : ""}`}
      >
        <nav className="rail" aria-label="Main navigation">
          <button
            className="brand-mark"
            aria-label="ZeekAgent home"
            data-tooltip="ZeekAgent home"
            onClick={() => navigate("sessions")}
          >
            <Glyph name="logo" size={42} />
          </button>
          {rail.map(([key, icon, label]) => (
            <button
              key={key}
              className={`rail-link ${page === key || (key === "agents" && libraryActive) ? "active" : ""}`}
              aria-label={label}
              data-tooltip={label}
              onClick={() => navigate(key)}
            >
              <Glyph name={icon} size={22} />
              <span>{label}</span>
            </button>
          ))}
          <div className="rail-bottom">
            <IconButton
              icon={theme === "dark" ? "sun" : "moon"}
              label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            />
            <button
              className={`rail-link ${page === "settings" ? "active" : ""}`}
              aria-label="Settings"
              data-tooltip="Settings"
              onClick={() => navigate("settings")}
            >
              <Glyph name="settings" size={22} />
              <span>Settings</span>
            </button>
          </div>
        </nav>
        {explorer.overlay && (
          <button
            className="explorer-backdrop"
            aria-label="Close session explorer"
            onClick={explorer.closeOverlay}
          />
        )}
        <ResizableExplorer
          visible={explorer.visible}
          overlay={explorer.overlay}
          sizing={explorer.sizing}
        >
          <div className="wordmark" data-tauri-drag-region>
            ZeekAgent<span data-tauri-drag-region>CORE</span>
          </div>
          <div className="workspace-label">
            <div className="workspace-heading">
              <span>Workspace</span>
              <div className="actions">
                <IconButton
                  icon="archive"
                  label="Archived and deleted workspaces"
                  onClick={() => openAction({ operation: "listWorkspaces" })}
                />
                <OpenWorkspaceButton compact />
              </div>
            </div>
            <WorkspacePicker
              value={workspaceId}
              workspaces={workspaces.rows}
              availability={workspaces.availability}
              onOpen={workspaces.refreshAvailability}
              onChange={(id) => {
                selectWorkspace(id);
                selectSession("");
              }}
            />
            {workspaceId && (
              <p className="workspace-path" data-no-i18n>
                {text(workspaces.selected?.root_path)}
              </p>
            )}
            {workspaces.availability[workspaceId] &&
              workspaces.availability[workspaceId] !== "available" && (
                <p className="workspace-availability" role="status">
                  <Glyph name="warning" size={14} />
                  {directoryLabel(workspaces.availability[workspaceId])}
                </p>
              )}
            <LoadMore operation="listWorkspaces" data={workspaces.data} />
          </div>
          <Button
            primary
            icon="plus"
            className="new-session"
            onClick={newSession}
          >
            New session
          </Button>
          <button
            className="search-shortcut"
            onClick={() =>
              openAction({
                operation: "searchMessages",
                options: {
                  query: workspaceId ? { workspace_id: workspaceId } : {},
                },
              })
            }
          >
            <Glyph name="search" size={16} />
            <span>Search anything</span>
            <kbd>Ctrl K</kbd>
          </button>
          {libraryActive ? (
            <>
              <div className="explorer-label">YOUR TOOLKIT</div>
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
            <>
              <SessionNavigation workspaces={workspaces.rows} />
              <button
                className="explorer-nav tree-link"
                onClick={() =>
                  openAction({
                    operation: "getSessionTree",
                    options: { path: { session_id: selectedSessionId } },
                  })
                }
              >
                <Glyph name="fork" />
                Session tree
                <Glyph name="chevron" size={14} />
              </button>
              <div className="explorer-note">
                <Glyph name="database" />
                Your tasks stay local.
                <br />
                Closing Studio stops its built-in service.
              </div>
            </>
          )}
          <button
            className="demo-guide"
            onClick={() =>
              openAction({
                operation: "listCommands",
                options: {
                  query: selectedSessionId
                    ? { session_id: selectedSessionId }
                    : {},
                },
              })
            }
          >
            <Glyph name="sparkle" />
            <span>
              Explore ZeekAgent<small>Commands and workspace tools</small>
            </span>
            <Glyph name="chevron" size={14} />
          </button>
        </ResizableExplorer>
        <main className="main-shell">
          <header className="topbar" data-tauri-drag-region>
            <div className="breadcrumb" data-tauri-drag-region>
              <IconButton
                icon="sidebar"
                label="Toggle session explorer"
                aria-expanded={explorer.visible}
                aria-controls="session-explorer"
                onClick={explorer.toggle}
              />
              <CurrentWorkspace workspaces={workspaces.rows} />
              <span className="slash" data-tauri-drag-region>
                /
              </span>
              <strong
                data-no-i18n={page === "sessions" && !!selectedSessionId}
                data-tauri-drag-region
              >
                {page === "sessions"
                  ? nameOf(session.row) || "New session"
                  : page === "settings"
                    ? "Settings"
                    : resourceNav.find(([key]) => key === page)?.[2] ||
                      (page === "workflows" ? "Workflows" : "Activity")}
              </strong>
            </div>
            <div className="topbar-controls" data-tauri-drag-region="false">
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
              <button
                className="service-status"
                aria-label="Local service"
                data-tooltip="Local service"
                aria-describedby="zeek-tooltip"
                onClick={() => client.setShowConnection(true)}
              >
                <span
                  className={`status-dot ${client.connected ? "completed" : "paused"}`}
                />
                <span>
                  Local service
                  <small>
                    {client.connecting
                      ? "Connecting…"
                      : client.connected
                        ? "Connected"
                        : "Disconnected"}
                  </small>
                </span>
              </button>
            </div>
            <WindowControls onError={notice} />
          </header>
          <div className="page-content">
            <ViewErrorBoundary
              resetKey={`${page}:${selectedSessionId}:${draftKey}`}
            >
              {page === "sessions" ? (
                <ConversationPage draftKey={draftKey} />
              ) : page === "settings" ? (
                <SettingsPage theme={theme} setTheme={setTheme} />
              ) : page === "workflows" ? (
                <Suspense
                  fallback={
                    <Localized>
                      <p className="empty">Loading…</p>
                    </Localized>
                  }
                >
                  <WorkflowPage />
                </Suspense>
              ) : page === "activity" ? (
                <ActivityPage />
              ) : (
                <ResourceLibrary kind={page} key={page} />
              )}
            </ViewErrorBoundary>
          </div>
          <footer className="statusbar">
            <button
              onClick={() =>
                openAction({
                  operation: "createGitOperation",
                  options: {
                    path: {
                      workspace_id:
                        workspaceId || text(session.row.workspace_id),
                    },
                  },
                })
              }
            >
              <Glyph name="branch" size={14} />
              {text(record(session.row.working_copy).branch, "Workspace")}
            </button>
            <button
              onClick={() =>
                openAction({
                  operation: "getSessionContext",
                  options: { path: { session_id: selectedSessionId } },
                })
              }
            >
              <Glyph name="database" size={14} />
              {typeof context.row.estimated_input_tokens === "number"
                ? String(context.row.estimated_input_tokens)
                : "—"}{" "}
              tokens
            </button>
            <span className="statusbar-spacer" />
            <span>Studio</span>
            <span className="footer-note">CoreService owns execution</span>
            <OperationMenu groups={["Service", "Credentials", "Commands"]} />
          </footer>
        </main>
        <ActionDialog />
        {client.showConnection && <ConnectionDialog />}
      </div>
    </Localized>
  );
}
