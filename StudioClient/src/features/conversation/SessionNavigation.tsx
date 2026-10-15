import { useEffect, useRef, useState } from "react";
import { request } from "../../bridge/channel-client";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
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
import { useSessionWorkspaces } from "./use-session-workspaces";

export function SessionNavigation({
  workspaces,
}: {
  workspaces: RecordValue[];
}) {
  const client = useClient();
  const { api, workspaceId, selectedSessionId, page, connected } = client;
  const current = useRef(client);
  current.current = client;
  const [archived, setArchived] = useState(false);
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState<string[]>([]);
  const options = {
    query: workspaceId ? { workspace_id: workspaceId } : {},
  };
  const sessions = useQuery("listSessions", options);
  const projects = useSessionWorkspaces(sessions.rows, workspaces);
  // Workspace archives affect presentation without rewriting each session's archive flag.
  useEffect(() => {
    if (connected) void api.read("listSessions", options, true).catch(() => {});
  }, [api, workspaceId, connected]);
  const rows = sessions.rows.filter((row) => {
    const workspace = projects.get(text(row.workspace_id));
    return (
      !workspace?.deleted_at &&
      Boolean(row.archived || workspace?.archived) === archived &&
      nameOf(row)
        .toLocaleLowerCase()
        .includes(filter.trim().toLocaleLowerCase())
    );
  });
  const groups = new Map<string, RecordValue[]>();
  for (const row of rows) {
    const id = text(row.workspace_id);
    const group = groups.get(id) || [];
    group.push(row);
    groups.set(id, group);
  }
  if (!filter.trim()) {
    for (const workspace of projects.values()) {
      const id = text(workspace.id);
      if (
        id &&
        Boolean(workspace.archived) === archived &&
        !workspace.deleted_at &&
        (!workspaceId || workspaceId === id) &&
        !groups.has(id)
      )
        groups.set(id, []);
    }
  }
  const changeArchive = async (row: RecordValue) => {
    const id = text(row.id);
    if (busy.includes(id)) return;
    setBusy((ids) => [...ids, id]);
    const endpoint = client.endpoint;
    const path = { session_id: id };
    const nextArchived = !row.archived;
    try {
      const fresh = await request("getSession", { path });
      if (current.current.endpoint !== endpoint || !current.current.connected)
        return;
      const response = await api.mutate("patchSession", {
        path,
        headers: versionHeaders(record(fresh.data), fresh.headers.etag),
        body: { archived: nextArchived },
      });
      if (current.current.endpoint !== endpoint) return;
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
      if (current.current.endpoint === endpoint)
        client.notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy((ids) => ids.filter((item) => item !== id));
    }
  };
  return (
    <Localized>
      <div className="explorer-label">Sessions</div>
      <div
        className="session-list-tabs"
        role="tablist"
        aria-label="Session list"
      >
        <button
          role="tab"
          aria-selected={!archived}
          onClick={() => setArchived(false)}
        >
          <Glyph name="sessions" size={14} />
          Active
        </button>
        <button
          role="tab"
          aria-selected={archived}
          onClick={() => setArchived(true)}
        >
          <Glyph name="archive" size={14} />
          Archived
        </button>
      </div>
      <div className="session-list-search">
        <Glyph name="search" size={14} />
        <input
          className="session-filter"
          aria-label="Filter sessions"
          placeholder="Filter sessions…"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
      </div>
      <div className="session-list" aria-label="Sessions">
        {[...groups].map(([id, group]) => (
          <WorkspaceSessionGroup
            key={id}
            workspaceId={id}
            workspace={projects.get(id)}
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
                  {!!row.active_run_id && (
                    <Localized>
                      <span
                        className="status-dot running"
                        aria-label="Running"
                        data-tooltip="Running"
                      />
                    </Localized>
                  )}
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
            {filter
              ? "No matching sessions."
              : archived
                ? "No archived sessions."
                : "Your conversations will appear here."}
          </p>
        )}
        <LoadMore
          operation="listSessions"
          options={options}
          data={sessions.data}
        />
      </div>
      <button
        className="explorer-nav"
        onClick={() =>
          client.openAction({
            operation: "listWorkspaces",
            initial: { tab: "Deleted sessions" },
          })
        }
      >
        <Glyph name="trash" />
        Session cleanup
        <Glyph name="chevron" size={14} />
      </button>
    </Localized>
  );
}
