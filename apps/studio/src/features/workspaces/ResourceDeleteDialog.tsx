import { useEffect, useRef, useState } from "react";
import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { useClient } from "../../state/client-context";
import { captureConnection, serviceScope } from "../../../../../packages/client-core/service-scope";
import {
  record,
  records,
  nameOf,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Button, Field, IconButton } from "../../../../../packages/design-system/ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { DeletionBlockers } from "./DeletionBlockers";
import { SessionStopBlocked, stopSessionWork } from "./stop-session";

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
  const [idle, setIdle] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<Error | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [activity, setActivity] = useState<RecordValue[]>([]);
  const [stopping, setStopping] = useState(false);
  const stopAttempt = useRef<RequestOptions | undefined>(undefined);
  const attempt = useRef<RequestOptions | undefined>(undefined);
  const scope = serviceScope(client);
  const requestScope = useRef({ scope, operation, id });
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
    if (
      requestScope.current.scope !== scope ||
      requestScope.current.operation !== operation ||
      requestScope.current.id !== id
    ) {
      attempt.current = undefined;
      stopAttempt.current = undefined;
      requestScope.current = { scope, operation, id };
    }
    setReady(false);
    setIdle(false);
    if (!id || !client.connected) return;
    setLoading(true);
    setTarget({});
    setError(null);
    void (async () => {
      try {
        const [resource, status] = await Promise.all([
          client.api.read(
            workspace ? "getWorkspace" : "getSession",
            { path: { [parameter]: id } },
            true,
          ),
          workspace
            ? Promise.resolve(null)
            : client.api.read(
                "getSessionActivity",
                { path: { session_id: id } },
                true,
              ),
        ]);
        const row = record(resource);
        if (!alive.current || generation.current !== stamp) return;
        setTarget(row);
        if (!workspace) {
          const state = record(status);
          setActivity(records(state.resources));
          setIdle(state.can_delete === true);
        }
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
    scope,
    client.connected,
    id,
    workspace,
    operation,
    parameter,
    revision,
  ]);
  const remove = async () => {
    if (busy || !ready || !client.connected) return;
    setBusy(true);
    setError(null);
    const ownsConnection = captureConnection(client);
    const canContinue = () =>
      alive.current &&
      current.current.connected &&
      ownsConnection(current.current);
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
    const finish = (result: RecordValue) => {
      setAccepted(true);
      setReady(false);
      clearSelection();
      client.dialog?.onSuccess?.(result);
      client.closeDialog();
      client.notice(
        workspace
          ? "Workspace deleted. The project folder was kept."
          : "Session deleted.",
      );
    };
    try {
      if (!workspace && !idle && !attempt.current) {
        setStopping(true);
        stopAttempt.current ??= {
          path: { session_id: id },
          headers: versionHeaders(target),
          body: { expected_version: target.version },
          requestId: crypto.randomUUID(),
        };
        await stopSessionWork(
          client.api,
          id,
          stopAttempt.current,
          setActivity,
          canContinue,
        );
        if (!canContinue()) return;
        const latest = record(
          await client.api.read(
            "getSession",
            { path: { session_id: id } },
            true,
          ),
        );
        if (!canContinue()) return;
        setTarget(latest);
        attempt.current = {
          path: { session_id: id },
          headers: versionHeaders(latest),
          requestId: crypto.randomUUID(),
        };
      }
      setStopping(false);
      attempt.current ??= {
        path: { [parameter]: id },
        headers: versionHeaders(target),
        requestId: crypto.randomUUID(),
      };
      const result = await client.api.mutate(operation, attempt.current);
      if (!canContinue()) return;
      finish(record(result.data));
    } catch (error) {
      if (!canContinue()) return;
      setError(error instanceof Error ? error : new Error(String(error)));
      if (error instanceof SessionStopBlocked) {
        stopAttempt.current = undefined;
        const latest = record(
          await client.api
            .read("getSession", { path: { session_id: id } }, true)
            .catch(() => target),
        );
        if (!canContinue()) return;
        setTarget(latest);
      }
      if (error instanceof ServiceError) {
        const details = record(record(error.detail.details).service);
        if (!workspace && attempt.current && details.job_id) {
          client.api.refresh("listSessions");
          finish(details);
          return;
        }
        if (
          error.detail.status &&
          error.detail.status >= 400 &&
          error.detail.status < 500 &&
          error.detail.status !== 408
        ) {
          attempt.current = undefined;
          stopAttempt.current = undefined;
          setReady(false);
        }
      }
    } finally {
      if (alive.current) {
        setBusy(false);
        setStopping(false);
      }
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
                ? "All sessions in this workspace will also be hidden. The project folder is kept. Deleted records cannot be restored."
                : "Stop all work associated with this session, then delete its private messages and attachments after it has safely stopped. Shared history and the original project folder are kept."}
            </p>
            {!workspace && (
              <>
                <p className="muted small">
                  Paused work is not executing, but it can still resume. This
                  action ends it too. Unknown results must be reconciled before
                  deletion; the session stays visible if stopping is blocked.
                </p>
                <p className="muted small">
                  Backups, exported files, long-term memories and published
                  shares are kept.
                </p>
              </>
            )}
            {loading && <p role="status">Checking deletion status…</p>}
            {busy && !accepted && (
              <p role="status">
                {stopping
                  ? "Stopping session work…"
                  : "Submitting deletion request…"}
              </p>
            )}
            {error && (
              <div className="error-panel" role="alert">
                <strong>{error.message}</strong>
              </div>
            )}
            <DeletionBlockers
              rows={blockers.length ? blockers : activity}
              activity={!workspace}
            />
          </div>
          <footer>
            <Button disabled={busy} onClick={close}>
              Close
            </Button>
            {!accepted && !ready && !loading && !!id && (
              <Button
                icon="refresh"
                onClick={() => {
                  attempt.current = undefined;
                  stopAttempt.current = undefined;
                  setRevision((value) => value + 1);
                }}
              >
                Refresh and review
              </Button>
            )}
            {!accepted && (
              <Button
                danger
                icon="trash"
                disabled={!ready || busy || !client.connected}
                onClick={() => void remove()}
              >
                {busy
                  ? stopping
                    ? "Stopping…"
                    : "Deleting…"
                  : attempt.current
                    ? "Retry deletion"
                    : workspace
                      ? "Delete workspace"
                      : idle
                        ? "Delete session"
                        : "Stop and delete session"}
              </Button>
            )}
          </footer>
        </section>
      </div>
    </Localized>
  );
}
