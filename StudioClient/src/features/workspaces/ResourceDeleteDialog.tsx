import { useEffect, useRef, useState } from "react";
import type { RequestOptions } from "../../bridge/channel-client";
import { ServiceError } from "../../bridge/protocol";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  nameOf,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Localized } from "../../i18n";
import { Button, Field, IconButton } from "../../ui";
import { JobMonitor } from "../shared/JobMonitor";
import { useModalFocus } from "../shared/use-modal-focus";
import { DeletionBlockers } from "./DeletionBlockers";

export function ResourceDeleteDialog() {
  const client = useClient();
  const current = useRef(client);
  current.current = client;
  const operation = client.dialog!.operation as
    "deleteWorkspace" | "deleteSession";
  const workspace = operation === "deleteWorkspace";
  const parameter = workspace ? "workspace_id" : "session_id";
  const [id, setId] = useState(client.dialog?.options?.path?.[parameter] || "");
  const [target, setTarget] = useState<RecordValue>({});
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<Error | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [jobId, setJobId] = useState("");
  const attempt = useRef<RequestOptions | undefined>(undefined);
  const panel = useRef<HTMLElement>(null);
  const alive = useRef(true);
  const generation = useRef(0);
  const close = () => {
    if (!busy) client.closeDialog();
  };
  useModalFocus(panel, close);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  useEffect(() => {
    const stamp = ++generation.current;
    setReady(false);
    if (!id || !client.connected) return;
    setLoading(true);
    setTarget({});
    setError(null);
    void (async () => {
      try {
        let row: RecordValue;
        try {
          row = record(
            await client.api.read(
              workspace ? "getWorkspace" : "getSession",
              { path: { [parameter]: id } },
              true,
            ),
          );
        } catch (error) {
          if (
            workspace ||
            !(error instanceof ServiceError) ||
            error.detail.status !== 404
          )
            throw error;
          const rows = await client.api.list("listSessions", {
            query: { deleted: true },
          });
          row = rows.find((item) => item.id === id) || {};
          if (!row.id) throw error;
        }
        if (!alive.current || generation.current !== stamp) return;
        setTarget(row);
        if (row.deletion_job_id) setJobId(text(row.deletion_job_id));
        setReady(
          !!row.id &&
            typeof row.version === "number" &&
            !row.deletion_job_id &&
            !row.purged_at,
        );
      } catch (error) {
        if (alive.current && generation.current === stamp)
          setError(error instanceof Error ? error : new Error(String(error)));
      } finally {
        if (alive.current && generation.current === stamp) setLoading(false);
      }
    })();
    return () => {
      generation.current++;
    };
  }, [
    client.api,
    client.endpoint,
    client.connected,
    id,
    workspace,
    parameter,
    revision,
  ]);
  const remove = async () => {
    if (busy || !ready || !client.connected) return;
    setBusy(true);
    setError(null);
    attempt.current ??= {
      path: { [parameter]: id },
      headers: versionHeaders(target),
      requestId: crypto.randomUUID(),
    };
    const endpoint = client.endpoint;
    const active = record(
      client.api.snapshot(
        client.api.key("getSession", {
          path: { session_id: client.selectedSessionId },
        }),
      ).data,
    );
    const clearSelection = () => {
      const latest = current.current;
      if (workspace) {
        if (latest.workspaceId === id) {
          latest.selectWorkspace("");
          latest.selectSession("");
        } else if (
          active.workspace_id === id &&
          latest.selectedSessionId === active.id
        )
          latest.selectSession("");
      } else if (latest.selectedSessionId === id) latest.selectSession("");
    };
    try {
      const result = await client.api.mutate(operation, attempt.current);
      if (!alive.current || current.current.endpoint !== endpoint) return;
      setAccepted(true);
      setReady(false);
      setJobId(text(record(result.data).job_id));
      clearSelection();
      client.dialog?.onSuccess?.(record(result.data));
    } catch (error) {
      if (!alive.current || current.current.endpoint !== endpoint) return;
      setError(error instanceof Error ? error : new Error(String(error)));
      if (error instanceof ServiceError) {
        const details = record(record(error.detail.details).service);
        if (!workspace && details.job_id) {
          setJobId(text(details.job_id));
          setReady(false);
          clearSelection();
        }
        if (
          error.detail.status &&
          error.detail.status >= 400 &&
          error.detail.status < 500 &&
          error.detail.status !== 408
        ) {
          attempt.current = undefined;
          setReady(false);
        }
      }
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  const blockers =
    error instanceof ServiceError
      ? records(record(record(error.detail.details).service).blocking_resources)
      : [];
  return (
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) close();
        }}
      >
        <section
          ref={panel}
          className="modal resource-delete-dialog"
          role="dialog"
          aria-modal="true"
          aria-label={workspace ? "Delete workspace" : "Delete session"}
        >
          <header>
            <h2>{workspace ? "Delete workspace" : "Delete session"}</h2>
            <IconButton
              icon="close"
              label="Close dialog"
              disabled={busy}
              onClick={close}
            />
          </header>
          <div className="modal-body">
            {!client.dialog?.options?.path?.[parameter] && (
              <Field label={workspace ? "Workspace ID" : "Session ID"}>
                <input
                  value={id}
                  disabled={busy || !!attempt.current || accepted}
                  onChange={(event) => setId(event.target.value)}
                />
              </Field>
            )}
            {!!target.id && (
              <div className="lifecycle-target">
                <strong data-no-i18n>{nameOf(target)}</strong>
                <small data-no-i18n>
                  {text(target.root_path) || text(target.id)}
                </small>
              </div>
            )}
            <p className="lifecycle-explanation">
              {workspace
                ? "All sessions in this workspace will also be hidden. The project folder is kept. Deleted records cannot be restored; private session data can be cleaned up separately."
                : "This session will be hidden immediately. A background job permanently removes its private messages and attachments. Shared history and the original project folder are kept."}
            </p>
            {!workspace && (
              <>
                <p className="muted small">
                  Stopped tasks release their file reservations after safety
                  checks. Running tasks and unknown results still block
                  deletion.
                </p>
                <p className="muted small">
                  Backups, exported files, long-term memories and published
                  shares are kept.
                </p>
              </>
            )}
            {loading && <p role="status">Loading latest resource…</p>}
            {busy && !accepted && (
              <p role="status">
                Checking active work and uncertain operations…
              </p>
            )}
            {accepted && (
              <p role="status">
                {workspace
                  ? "Workspace deleted. The project folder was kept."
                  : "Session hidden. Track progress or continue a failed cleanup from Session cleanup in the sidebar."}
              </p>
            )}
            {error && (
              <div className="error-panel" role="alert">
                <strong>{error.message}</strong>
              </div>
            )}
            <DeletionBlockers rows={blockers} />
            {!!jobId && <JobMonitor id={jobId} />}
          </div>
          <footer>
            <Button disabled={busy} onClick={close}>
              Close
            </Button>
            {!accepted && !jobId && !ready && !loading && !!id && (
              <Button
                icon="refresh"
                onClick={() => {
                  attempt.current = undefined;
                  setRevision((value) => value + 1);
                }}
              >
                Refresh and review
              </Button>
            )}
            {!accepted && !jobId && (
              <Button
                danger
                icon="trash"
                disabled={!ready || busy || !client.connected}
                onClick={() => void remove()}
              >
                {busy
                  ? "Checking deletion…"
                  : attempt.current
                    ? "Retry deletion"
                    : workspace
                      ? "Delete workspace"
                      : "Delete session"}
              </Button>
            )}
          </footer>
        </section>
      </div>
    </Localized>
  );
}
