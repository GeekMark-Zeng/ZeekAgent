import { useEffect, useRef, useState } from "react";
import { request } from "../../bridge/channel-client";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery, useQuerySnapshot } from "../../state/queries";
import {
  nameOf,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { LoadMore } from "../shared/LoadMore";
import { WorkspaceSessionGroup } from "./WorkspaceSessionGroup";
import { SessionActivityIndicator } from "./SessionActivityIndicator";
import { useSessionWorkspaces } from "./use-session-workspaces";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { useWorkspaceAvailability } from "../workspaces/use-workspace-availability";
import { workspacePathHints } from "../workspaces/workspace-path-hints";
import { captureConnection, serviceScope } from "../../state/service-scope";

export function SessionNavigation({
  workspaces,
  archived = false,
  workspaceFilter = "",
}: {
  workspaces: RecordValue[];
  archived?: boolean;
  workspaceFilter?: string;
}) {
  const client = useClient();
  const scope = serviceScope(client);
  const { api, selectedSessionId, page, connected } = client;
  const current = useRef(client);
  current.current = client;
  const [busy, setBusy] = useState<string[]>([]);
  const options = {
    query: workspaceFilter ? { workspace_id: workspaceFilter } : {},
  };
  const sessions = useQuery("listSessions", options);
  const projects = useSessionWorkspaces(sessions.rows, workspaces);
  // Workspace archives affect presentation without rewriting each session's archive flag.
  useEffect(() => {
    if (connected && !api.snapshot(api.key("listSessions", options)).loading)
      void api.read("listSessions", options, true).catch(() => {});
  }, [api, connected, archived, workspaceFilter]);
  const rows = sessions.rows.filter((row) => {
    const workspace = projects.get(text(row.workspace_id));
    return (
      !row.deleted_at &&
      (!workspaceFilter || row.workspace_id === workspaceFilter) &&
      !workspace?.deleted_at &&
      Boolean(row.archived || workspace?.archived) === archived
    );
  });
  const groups = new Map<string, RecordValue[]>();
  for (const row of rows) {
    const id = text(row.workspace_id);
    const group = groups.get(id) || [];
    group.push(row);
    groups.set(id, group);
  }
  for (const workspace of projects.values()) {
    const id = text(workspace.id);
    if (workspaceFilter && id !== workspaceFilter) continue;
    if (
      id &&
      Boolean(workspace.archived) === archived &&
      !workspace.deleted_at &&
      !groups.has(id)
    )
      groups.set(id, []);
  }
  const visibleWorkspaces = Array.from(groups.keys(), (id) => projects.get(id) ?? { id });
  const hints = workspacePathHints(visibleWorkspaces);
  const { availability } = useWorkspaceAvailability(visibleWorkspaces);
  const changeArchive = async (row: RecordValue) => {
    const id = text(row.id);
    if (busy.includes(id)) return;
    setBusy((ids) => [...ids, id]);
    const ownsConnection = captureConnection(client);
    const path = { session_id: id };
    const nextArchived = !row.archived;
    try {
      const fresh = await request("getSession", { path });
      if (!ownsConnection(current.current) || !current.current.connected)
        return;
      const response = await api.mutate("patchSession", {
        path,
        headers: versionHeaders(record(fresh.data), fresh.headers.etag),
        body: { archived: nextArchived },
      });
      if (!ownsConnection(current.current)) return;
      api.set("getSession", { path }, response.data);
      // Keep both categories in one snapshot and retain its pagination cursor.
      const cached = record(
        api.snapshot(api.key("listSessions", options)).data,
      );
      if (Array.isArray(cached.items))
        api.set("listSessions", options, {
          ...cached,
          items: cached.items.map((item) =>
            record(item).id === id ? response.data : item,
          ),
        });
      if (nextArchived && current.current.selectedSessionId === id)
        current.current.selectSession("");
      client.notice(nextArchived ? "Session archived." : "Session restored.");
    } catch (error) {
      if (ownsConnection(current.current))
        client.notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy((ids) => ids.filter((item) => item !== id));
    }
  };
  return (
    <Localized>
      {!archived && (
        <div className="session-navigation-heading">
          <span>Workspaces</span>
          <OpenWorkspaceButton compact />
        </div>
      )}
      <div className="session-list" aria-label="Sessions">
        {[...groups].map(([id, group]) => (
          <WorkspaceSessionGroup
            key={JSON.stringify([scope, id])}
            preferenceKey={`zeek-studio-workspace-collapsed:${encodeURIComponent(scope)}:${id}`}
            workspaceId={id}
            workspace={projects.get(id)}
            pathHint={hints.get(id)}
            status={availability[id]}
          >
            {group.map((row) => (
              <div
                key={text(row.id)}
                role="group"
                aria-label={nameOf(row)}
                data-no-i18n
                className={`session-item ${selectedSessionId === row.id && page === "sessions" ? "selected" : ""}`}
              >
                <button
                  className="session-open"
                  data-tooltip={nameOf(row)}
                  aria-describedby="zeek-tooltip"
                  aria-current={
                    selectedSessionId === row.id && page === "sessions"
                      ? "page"
                      : undefined
                  }
                  onClick={() => client.selectSession(text(row.id))}
                >
                  {!!row.parent_session_id && <Glyph name="fork" size={14} />}
                  <span className="session-copy">
                    <strong>{nameOf(row)}</strong>
                  </span>
                  <SessionActivityIndicator id={text(row.id)} />
                </button>
                {!projects.get(id)?.archived && (
                  <IconButton
                    className="icon-button session-row-action"
                    icon={row.archived ? "unarchive" : "archive"}
                    label={row.archived ? "Restore session" : "Archive session"}
                    disabled={!connected || busy.includes(text(row.id))}
                    onClick={() => void changeArchive(row)}
                  />
                )}
                <IconButton
                  className="icon-button session-row-delete"
                  icon="trash"
                  label="Delete session"
                  disabled={!connected || busy.includes(text(row.id))}
                  onClick={() =>
                    client.openAction({
                      operation: "deleteSession",
                      options: { path: { session_id: text(row.id) } },
                    })
                  }
                />
              </div>
            ))}
          </WorkspaceSessionGroup>
        ))}
        {sessions.error && (
          <p role="alert" className="muted small">
            {sessions.error.message}
            <Button
              icon="refresh"
              onClick={() => void sessions.reload().catch(() => {})}
            >
              Refresh
            </Button>
          </p>
        )}
        {sessions.loaded && !rows.length && (
          <p className="session-list-empty">
            {archived
              ? "No archived sessions."
              : "Your sessions will appear here."}
          </p>
        )}
        {!sessions.loaded && !sessions.error && (
          <p role="status">Loading sessions…</p>
        )}
        {archived || workspaceFilter ? (
          <LoadMore operation="listSessions" options={options} data={sessions.data} />
        ) : (
          <DirectoryMore key={scope} />
        )}
      </div>
    </Localized>
  );
}

function DirectoryMore() {
  const { api, connected, notice } = useClient();
  const workspaces = useQuerySnapshot(api, api.key("listWorkspaces"));
  const sessions = useQuerySnapshot(api, api.key("listSessions"));
  const [busy, setBusy] = useState(false);
  const folders = !!record(workspaces.data).next_cursor;
  const chats = !!record(sessions.data).next_cursor;
  if (!folders && !chats) return null;

  const load = async () => {
    setBusy(true);
    const results = await Promise.allSettled([
      folders && api.appendDirectoryPage("listWorkspaces"),
      chats && api.appendDirectoryPage("listSessions"),
    ]);
    setBusy(false);
    const failure = results.find(result => result.status === "rejected");
    if (failure) notice(failure.reason.message);
  };
  const label = folders && chats ? "More workspaces & sessions"
    : folders ? "Load more workspaces" : "Load more sessions";
  return (
    <Button
      className="session-directory-more"
      icon="down"
      iconOnly={false}
      disabled={!connected || busy || workspaces.loading || sessions.loading}
      aria-busy={busy}
      onClick={() => void load()}
    >
      {busy ? "Loading\u2026" : label}
    </Button>
  );
}
