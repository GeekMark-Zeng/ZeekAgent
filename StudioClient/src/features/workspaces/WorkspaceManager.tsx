import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { nameOf, record, text } from "../../state/records";
import { Button, Badge, Field, Glyph, IconButton, Tabs } from "../../ui";
import { Localized } from "../../i18n";
import { useModalFocus } from "../shared/use-modal-focus";
import { LoadMore } from "../shared/LoadMore";
import { WorkspaceActions } from "./WorkspaceActions";
import {
  useWorkspaceAvailability,
  directoryLabel,
} from "./use-workspace-availability";

export function WorkspaceManager() {
  const client = useClient();
  const [tab, setTab] = useState("Archived");
  const [search, setSearch] = useState("");
  const [sessionWorkspace, setSessionWorkspace] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const deleted = tab === "Deleted workspaces";
  const sessions = tab === "Deleted sessions";
  const options = {
    query: sessions
      ? {
          deleted: true,
          ...(sessionWorkspace ? { workspace_id: sessionWorkspace } : {}),
        }
      : { deleted, ...(!deleted ? { archived: tab === "Archived" } : {}) },
  };
  const operation = sessions ? "listSessions" : "listWorkspaces";
  const query = useQuery(operation, options);
  const { availability, refreshAvailability } = useWorkspaceAvailability(
    sessions ? [] : query.rows,
  );
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, () => {
    if (!busy) client.closeDialog();
  });
  useEffect(() => {
    if (client.connected)
      void client.api.read(operation, options, true).catch(() => {});
  }, [client.api, client.connected, tab, sessionWorkspace]);
  const visible = query.rows.filter((row) =>
    [nameOf(row), text(row.root_path), text(row.id)]
      .join(" ")
      .toLocaleLowerCase()
      .includes(search.toLocaleLowerCase()),
  );
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget && !busy)
            client.closeDialog();
        }}
      >
        <section
          ref={panel}
          className="modal large workspace-manager"
          role="dialog"
          aria-modal="true"
          aria-label="Manage workspaces"
        >
          <header>
            <div>
              <h2>Manage workspaces</h2>
              <p>Restore archived workspaces and inspect deleted records.</p>
            </div>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={!!busy}
              onClick={client.closeDialog}
            />
          </header>
          <div className="modal-body">
            <Tabs
              items={["Archived", "Deleted workspaces", "Deleted sessions"]}
              value={tab}
              onChange={setTab}
            />
            <div className="lifecycle-toolbar">
              <input
                aria-label="Filter records"
                placeholder="Search by name or path…"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
              <IconButton
                icon="refresh"
                label="Refresh"
                onClick={() => {
                  refreshAvailability();
                  void query.reload().catch(() => {});
                }}
              />
            </div>
            {sessions && (
              <Field label="Workspace ID filter">
                <input
                  value={sessionWorkspace}
                  onChange={(event) => setSessionWorkspace(event.target.value)}
                  placeholder="All workspaces"
                />
              </Field>
            )}
            <p className="muted small lifecycle-explanation">
              {sessions
                ? "Deleted sessions cannot be restored. Open an existing cleanup job to inspect progress or resume a failed cleanup."
                : deleted
                  ? "Deleted registrations are read-only. Original project folders are kept. View their sessions to clean up private data separately."
                  : "Archiving prevents new sessions, forks and turns. Existing runs continue; restore the workspace to start new work."}
            </p>
            {(error || query.error) && (
              <p className="error-panel" role="alert">
                {error || query.error?.message}
              </p>
            )}
            {visible.map((row) => (
              <div
                className={`lifecycle-row ${availability[text(row.id)] === "missing" ? "directory-missing" : ""}`}
                role="group"
                aria-label={nameOf(row)}
                data-no-i18n
                key={text(row.id)}
              >
                <Glyph name={sessions ? "chat" : "folder"} size={19} />
                <div className="lifecycle-copy">
                  <strong>{nameOf(row)}</strong>
                  <small>{text(row.root_path) || text(row.id)}</small>
                  {row.deleted_at ? (
                    <small>{text(row.deleted_at)}</small>
                  ) : availability[text(row.id)] &&
                    availability[text(row.id)] !== "available" ? (
                    <Badge>{directoryLabel(availability[text(row.id)])}</Badge>
                  ) : null}
                  {!!row.purged_at && <Badge>Cleanup complete</Badge>}
                </div>
                <div className="actions">
                  {!deleted && !sessions && (
                    <WorkspaceActions
                      workspace={row}
                      disabled={!!busy}
                      onPendingChange={(pending) =>
                        setBusy(pending ? text(row.id) : "")
                      }
                      onError={setError}
                      onArchived={() => {
                        const cached = record(
                          client.api.snapshot(
                            client.api.key(operation, options),
                          ).data,
                        );
                        if (Array.isArray(cached.items))
                          client.api.set(operation, options, {
                            ...cached,
                            items: cached.items.filter(
                              (item) => record(item).id !== row.id,
                            ),
                          });
                      }}
                    />
                  )}
                  {deleted && (
                    <IconButton
                      icon="sessions"
                      label="View deleted sessions"
                      onClick={() => {
                        setSessionWorkspace(text(row.id));
                        setTab("Deleted sessions");
                      }}
                    />
                  )}
                  {sessions &&
                    (row.deletion_job_id ? (
                      <IconButton
                        icon="activity"
                        label="View cleanup job"
                        onClick={() =>
                          client.openAction({
                            operation: "getJob",
                            options: {
                              path: { job_id: text(row.deletion_job_id) },
                            },
                          })
                        }
                      />
                    ) : (
                      !row.purged_at && (
                        <IconButton
                          icon="trash"
                          label="Clean up session"
                          onClick={() =>
                            client.openAction({
                              operation: "deleteSession",
                              options: { path: { session_id: text(row.id) } },
                            })
                          }
                        />
                      )
                    ))}
                </div>
              </div>
            ))}
            {!visible.length && query.loaded && (
              <p className="muted">No matching records.</p>
            )}
            <LoadMore
              operation={operation}
              options={options}
              data={query.data}
            />
          </div>
          <footer>
            <Button onClick={client.closeDialog} disabled={!!busy}>
              Close
            </Button>
          </footer>
        </section>
      </div>
    </Localized>
  );
}
