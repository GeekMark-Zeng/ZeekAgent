import { lazy, Suspense, useEffect, useState } from "react";
import { useClient, type Page } from "./state/client-context";
import { useCurrentSession, useQuery } from "./state/queries";
import { nameOf, record, records, text, versionHeaders } from "./state/records";
import { usePreferences } from "./preferences";
import { Localized } from "./i18n";
import { Button, Glyph, IconButton, type IconName } from "./ui";
import { ConversationPage } from "./features/conversation/ConversationPage";
import { ResourceLibrary } from "./features/shared/ResourceLibrary";
import { SettingsPage } from "./features/settings/SettingsPage";
import { ActivityPage } from "./features/activity/ActivityPage";
import { ActionDialog } from "./features/shared/ActionDialog";
import { ConnectionDialog } from "./features/shared/ConnectionDialog";
import { OperationMenu } from "./features/shared/OperationMenu";
import { OpenWorkspaceButton } from "./features/workspaces/OpenWorkspaceButton";
import { useWorkspaceChoices } from "./features/workspaces/use-workspace-choices";
import { LoadMore } from "./features/shared/LoadMore";
import { WindowControls } from "./WindowControls";
import { desktopAvailable } from "./bridge/channel-client";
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
  ["sessions", "copy", "Sessions"],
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
  const [explorer, setExplorer] = useState(true);
  const [filter, setFilter] = useState("");
  const [archived, setArchived] = useState(false);
  const workspaces = useWorkspaceChoices(workspaceId);
  const session = useCurrentSession();
  const providerWorkspace = workspaceId || text(session.row.workspace_id);
  const providers = useQuery(
    "listProviders",
    providerWorkspace ? { query: { workspace_id: providerWorkspace } } : {},
  );
  const agents = useQuery(
    "listAgents",
    providerWorkspace ? { query: { workspace_id: providerWorkspace } } : {},
  );
  const sessionOptions = {
    query: { archived, ...(workspaceId ? { workspace_id: workspaceId } : {}) },
  };
  const sessions = useQuery("listSessions", sessionOptions);
  const context = useQuery(
    "getSessionContext",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId,
  );
  const libraryActive = resourceNav.some(([key]) => key === page);
  const modelOptions = providers.rows
    .filter((row) => row.enabled !== false)
    .flatMap((provider) =>
      records(record(provider.definition).model_profiles).map((model) => ({
        value: `${text(provider.id)}/${text(model.name)}`,
        label: `${text(model.name)} · ${nameOf(provider)}`,
      })),
    );
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("zeek-studio-theme", theme);
  }, [theme]);
  useEffect(() => {
    if (!selectedSessionId && sessions.rows.length)
      selectSession(text(sessions.rows[0].id));
  }, [selectedSessionId, sessions.data]);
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
        client.closeDialog();
        client.setShowConnection(false);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [workspaceId]);
  const patchSession = (body: unknown) =>
    void api
      .mutate("patchSession", {
        path: { session_id: selectedSessionId },
        headers: versionHeaders(session.row, session.response?.headers.etag),
        body,
      })
      .catch((error) => notice(error.message));
  const newSession = () =>
    openAction({
      operation: "createSession",
      initial: {
        title: "New session",
        workspace_id: workspaceId || null,
        execution_mode: "trusted_local",
      },
      onSuccess: (row) => {
        selectSession(text(row.id));
        navigate("sessions");
      },
    });
  return (
    <Localized>
      <div
        className={`app ${desktopAvailable() ? "desktop-window" : ""} ${explorer ? "" : "explorer-hidden"}`}
      >
        <nav className="rail" aria-label="Main navigation">
          <button
            className="brand-mark"
            aria-label="ZeekAgent home"
            data-tooltip="ZeekAgent home"
            onClick={() => navigate("sessions")}
          >
            <Glyph name="logo" size={28} />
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
        <aside className="explorer">
          <div className="wordmark" data-tauri-drag-region>
            ZeekAgent<span data-tauri-drag-region>CORE</span>
          </div>
          <div className="workspace-label">
            <div className="workspace-heading">
              <label htmlFor="workspace-filter">Workspace</label>
              <OpenWorkspaceButton compact />
            </div>
            <select
              id="workspace-filter"
              aria-label="Workspace filter"
              value={workspaceId}
              onChange={(e) => {
                selectWorkspace(e.target.value);
                selectSession("");
              }}
            >
              <option value="">All workspaces</option>
              {workspaces.rows.map((row) => (
                <option data-no-i18n key={text(row.id)} value={text(row.id)}>
                  {nameOf(row)}
                </option>
              ))}
            </select>
            {workspaceId && (
              <p className="workspace-path" data-no-i18n>
                {text(workspaces.selected?.root_path)}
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
              <div className="explorer-label">
                {archived ? "ARCHIVE" : "RECENT SESSIONS"}
                <button onClick={() => setArchived(!archived)}>
                  {archived ? "Back" : "Archive"}
                </button>
              </div>
              <input
                className="session-filter"
                aria-label="Filter sessions"
                placeholder="Filter sessions…"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
              <div className="session-list">
                {sessions.rows
                  .filter((row) =>
                    nameOf(row).toLowerCase().includes(filter.toLowerCase()),
                  )
                  .map((row) => (
                    <button
                      key={text(row.id)}
                      className={`session-item ${row.parent_session_id ? "nested" : ""} ${selectedSessionId === row.id && page === "sessions" ? "selected" : ""}`}
                      onClick={() => {
                        selectSession(text(row.id));
                        navigate("sessions");
                      }}
                    >
                      <span
                        className={`status-dot ${row.active_run_id ? "running" : "idle"}`}
                      />
                      <span>
                        <strong data-no-i18n>{nameOf(row)}</strong>
                        <small>
                          {row.parent_session_id
                            ? "Forked session"
                            : row.workspace_id
                              ? nameOf(
                                  workspaces.rows.find(
                                    (w) => w.id === row.workspace_id,
                                  ),
                                )
                              : "No workspace"}{" "}
                          · {text(row.mode)}
                        </small>
                      </span>
                    </button>
                  ))}
                {sessions.loaded && !sessions.rows.length && (
                  <p className="muted small">No matching sessions.</p>
                )}
                {!!sessions.row.next_cursor && (
                  <Button
                    onClick={() =>
                      void api
                        .list("listSessions", sessionOptions)
                        .then((rows) =>
                          api.set("listSessions", sessionOptions, {
                            ...sessions.row,
                            items: rows,
                            next_cursor: null,
                          }),
                        )
                        .catch((error) => notice(error.message))
                    }
                  >
                    Load more
                  </Button>
                )}
              </div>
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
        </aside>
        <main className="main-shell">
          <header className="topbar" data-tauri-drag-region>
            <div className="breadcrumb" data-tauri-drag-region>
              <IconButton
                icon="sidebar"
                label="Toggle session explorer"
                onClick={() => setExplorer(!explorer)}
              />
              <span data-tauri-drag-region>ZeekAgent</span>
              <span data-tauri-drag-region>/</span>
              <strong data-no-i18n={page === "sessions"} data-tauri-drag-region>
                {page === "sessions"
                  ? nameOf(session.row) || "Studio"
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
              {page === "sessions" && selectedSessionId && (
                <>
                  <select
                    aria-label="Agent mode"
                    value={text(session.row.mode, "build")}
                    onChange={(e) => patchSession({ mode: e.target.value })}
                  >
                    <option value="build">Build</option>
                    <option value="plan">Plan</option>
                    {agents.rows
                      .filter(
                        (agent) =>
                          agent.enabled !== false &&
                          record(agent.definition).type === "main" &&
                          !["build", "plan"].includes(
                            text(record(agent.definition).name),
                          ),
                      )
                      .map((agent) => (
                        <option
                          key={text(agent.id)}
                          value={text(record(agent.definition).name)}
                        >
                          {text(record(agent.definition).name)}
                        </option>
                      ))}
                  </select>
                  <select
                    aria-label="Session model"
                    value={text(session.row.model_ref)}
                    onChange={(e) =>
                      patchSession({ model_ref: e.target.value || null })
                    }
                  >
                    <option value="">Use default model</option>
                    {!!session.row.model_ref &&
                      !modelOptions.some(
                        (option) => option.value === session.row.model_ref,
                      ) && (
                        <option value={text(session.row.model_ref)}>
                          {text(session.row.model_ref)}
                        </option>
                      )}
                    {modelOptions.map((model) => (
                      <option key={model.value} value={model.value}>
                        {model.label}
                      </option>
                    ))}
                  </select>
                </>
              )}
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
            {page === "sessions" ? (
              <ConversationPage />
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
              {text(record(session.row.working_copy).branch, "Working copy")}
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
