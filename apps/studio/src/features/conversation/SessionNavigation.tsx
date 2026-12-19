import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { Localized } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  nameOf,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { LoadMore } from "../shared/LoadMore";
import { DirectoryEnd, SessionList } from "./SessionDirectory";
import { WorkspaceSessionGroup } from "./WorkspaceSessionGroup";
import { SessionActivityIndicator } from "./SessionActivityIndicator";
import { useSessionWorkspaces } from "./use-session-workspaces";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { useWorkspaceAvailability } from "../workspaces/use-workspace-availability";
import { workspacePathHints } from "../../../../../packages/client-core/workspaces/workspace-path-hints";
import { captureConnection, serviceScope } from "../../../../../packages/client-core/service-scope";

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
  // Keep already visible folders in place when their first session arrives on a later page.
  const previous = useRef<{ key: string; ids: string[] }>(undefined);
  const orderKey = JSON.stringify([scope, archived, workspaceFilter, sessions.row.snapshot_cursor]);
  const order = new Set(previous.current?.key === orderKey && sessions.row.snapshot_cursor
    ? previous.current.ids.filter(id => groups.has(id)) : []);
  for (const id of groups.keys()) order.add(id);
  const ids = Array.from(order);
  useLayoutEffect(() => { previous.current = { key: orderKey, ids }; });
  const visibleWorkspaces = ids.map(id => projects.get(id) ?? { id });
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
      <SessionList count={sessions.rows.length + workspaces.length}>
        {ids.map(id => (
          <WorkspaceSessionGroup
            key={JSON.stringify([scope, id])}
            preferenceKey={`zeek-studio-workspace-collapsed:${encodeURIComponent(scope)}:${id}`}
            workspaceId={id}
            workspace={projects.get(id)}
            pathHint={hints.get(id)}
            status={availability[id]}
          >
            {groups.get(id)!.map((row) => (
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
          <DirectoryEnd key={scope} />
        )}
      </SessionList>
    </Localized>
  );
}
