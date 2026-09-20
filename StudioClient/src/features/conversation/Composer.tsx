import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  records,
  text,
  number,
  versionHeaders,
  stableKey,
  type RecordValue,
} from "../../state/records";
import {
  request,
  uploadFile,
  type RequestOptions,
} from "../../bridge/channel-client";
import { Glyph, IconButton, Badge } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { ComposerSettings } from "./ComposerSettings";
import { MenuSelect } from "../shared/MenuSelect";
import { menuControlIcons } from "../shared/menu-control-icons";
import { DraftSessionCreation } from "./draft-session";
import { useComposerHeight } from "./use-composer-height";
const creations = new Map<string, DraftSessionCreation>();
const requestIds = new Map<string, string>();
const drafts = new Map<string, string>();
export function Composer({
  session: providedSession,
  run,
  onRun,
  draftKey = "new",
  onDraftChange,
  onSessionCreated,
  onPendingInput,
}: {
  session: RecordValue;
  run: RecordValue;
  onRun: (id: string) => void;
  draftKey?: string;
  onDraftChange?: (value: RecordValue) => void;
  onSessionCreated?: (session: RecordValue) => void;
  onPendingInput?: (input: RecordValue | null) => void;
}) {
  const { api, notice, openAction, endpoint, connected } = useClient();
  const sessionId = text(providedSession.id);
  const t = useTranslation();
  const storageKey = `${endpoint}:${sessionId || draftKey}`;
  const session =
    (!sessionId && creations.get(storageKey)?.settings) || providedSession;
  const retired = !sessionId && !!creations.get(storageKey)?.retired;
  const workspace = useQuery(
    "getWorkspace",
    { path: { workspace_id: text(session.workspace_id) } },
    !!session.workspace_id,
  );
  const archived = !!session.archived || !!workspace.row.archived;
  const storage = useRef(storageKey);
  storage.current = storageKey;
  const alive = useRef(true);
  const pending = useRef(false);
  const pendingCancellation = useRef("");
  const [creationStarted, setCreationStarted] = useState(
    () => !sessionId && creations.has(storageKey),
  );
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, [endpoint]);
  const [updatingSettings, setUpdatingSettings] = useState(false);
  const [draft, setDraftValue] = useState(() => drafts.get(storageKey) || "");
  const input = useComposerHeight(draft);
  const setDraft = (value: string) => {
    setDraftValue(value);
    drafts.set(storage.current, value);
  };
  const [attachments, setAttachments] = useState<RecordValue[]>([]);
  const [busyAction, setBusyAction] = useState("steer");
  const [sending, setSending] = useState(false);
  const [cancellingRunId, setCancellingRunId] = useState("");
  const [uploading, setUploading] = useState(false);
  const busy = [
    "queued",
    "running",
    "waiting_approval",
    "waiting_input",
    "paused",
    "cancelling",
    "recovery_required",
  ].includes(text(run.status));
  const archiveBlocked = archived && !(busy && busyAction === "steer");
  const cancelling = !!run.id && cancellingRunId === text(run.id);
  const steeringBlocked =
    busy &&
    busyAction === "steer" &&
    (cancelling ||
      ["queued", "cancelling", "recovery_required"].includes(text(run.status)));
  const sendBlocked =
    sending ||
    retired ||
    archiveBlocked ||
    !connected ||
    uploading ||
    updatingSettings ||
    steeringBlocked ||
    (!draft.trim() && !attachments.length);
  const commandName = draft.trim().split(/\s+/)[0].slice(1);
  const mention = draft.match(/@([\w-]*)$/)?.[1];
  const catalog = useQuery(
    "getCatalog",
    {
      path: { kind: mention !== undefined ? "agents" : "commands" },
      query: {
        ...(sessionId ? { session_id: sessionId } : {}),
        query: mention ?? commandName,
      },
    },
    mention !== undefined || draft.startsWith("/"),
  );
  const send = async () => {
    if (pending.current || sendBlocked) return;
    pending.current = true;
    setSending(true);
    const wasDraft = !sessionId;
    try {
      if (draft.trim().startsWith("/")) {
        const [name, ...rest] = draft.trim().slice(1).split(/\s+/);
        if (
          wasDraft &&
          !["help", "agents", "skills", "mcp", "permissions"].includes(name)
        ) {
          notice("Send your first message before using session commands.");
          return;
        }
        const args =
          name === "model"
            ? { model_ref: rest.join(" ") }
            : rest.length
              ? { command: rest.join(" ") }
              : {};
        if (alive.current)
          openAction({
            operation: "executeCommand",
            initial: {
              name,
              args,
              ...(!wasDraft
                ? {
                    session_id: sessionId,
                    expected_version: number(session.version, 1),
                  }
                : {}),
            },
          });
        return;
      }
      const input = {
        content_blocks: [
          ...(draft.trim() ? [{ type: "text", text: draft }] : []),
          ...attachments
            .filter((a) => text(a.media_type).startsWith("image/"))
            .map((a) => ({ type: "image", artifact_id: a.id, detail: "auto" })),
        ],
        attachments: attachments.map((a) => text(a.id)),
        mentioned_agents: [
          ...new Set(
            [...draft.matchAll(/@([a-zA-Z0-9_-]+)/g)].map((m) => m[1]),
          ),
        ],
      };
      if (wasDraft) {
        setCreationStarted(true);
        onPendingInput?.(input);
        let creation = creations.get(storageKey);
        if (!creation) {
          creation = new DraftSessionCreation();
          creations.set(storageKey, creation);
        }
        const started = await creation.ensure(api, session, input);
        const target = api.acceptSessionStart(started);
        drafts.delete(storageKey);
        creations.delete(storageKey);
        if (alive.current) {
          setDraft("");
          setAttachments([]);
          onSessionCreated?.(target);
          onRun(text(record(started.run).run_id));
        }
        return;
      }
      const steering = busy && busyAction === "steer";
      const operation = steering ? "submitRunInput" : "createTurn";
      const options: RequestOptions = steering
        ? {
            path: { run_id: text(run.id) },
            headers: versionHeaders(run),
            body: {
              kind: "steer",
              input,
              expected_generation: number(run.generation, 1),
            },
          }
        : {
            path: { session_id: sessionId },
            body: {
              input,
              mode: session.mode,
              model_ref: session.model_ref ?? null,
              busy_action: busy ? "queue" : "reject",
            },
          };
      const identity = `${endpoint}:${operation}:${stableKey(options)}`;
      const requestId = requestIds.get(identity) || crypto.randomUUID();
      requestIds.set(identity, requestId);
      const response = await request(operation, { ...options, requestId });
      requestIds.delete(identity);
      const accepted = record(response.data);
      drafts.delete(storageKey);
      creations.delete(storageKey);
      if (alive.current) {
        if (accepted.run_id && !busy) onRun(text(accepted.run_id));
        setDraft("");
        setAttachments([]);
      }
      api.refresh();
      if (steering) notice("Guidance accepted; waiting for a safe boundary.");
      else if (busy) notice("Turn queued.");
    } catch (error) {
      if (wasDraft && !creations.get(storageKey)?.settings) {
        if (!creations.get(storageKey)?.retired) creations.delete(storageKey);
        if (alive.current) setCreationStarted(false);
      }
      if (alive.current)
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      if (wasDraft && alive.current) onPendingInput?.(null);
      if (alive.current) setSending(false);
    }
  };
  const attach = async () => {
    setUploading(true);
    try {
      const response = await uploadFile("message", sessionId || undefined);
      setAttachments((current) => [...current, record(response.data)]);
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setUploading(false);
    }
  };
  const cancel = async () => {
    const runId = text(run.id);
    if (
      !runId ||
      !busy ||
      !connected ||
      run.status === "cancelling" ||
      pendingCancellation.current === runId
    )
      return;
    pendingCancellation.current = runId;
    setCancellingRunId(runId);
    try {
      await request("cancelRun", {
        path: { run_id: runId },
        headers: versionHeaders(run),
        body: {
          expected_version: number(run.version),
          expected_generation: number(run.generation),
        },
      });
      api.refresh();
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (pendingCancellation.current === runId) {
        pendingCancellation.current = "";
        if (alive.current) setCancellingRunId("");
      }
    }
  };
  return (
    <Localized>
      <div className="composer-wrap">
        {(draft.startsWith("/") || mention !== undefined) &&
          catalog.rows.length > 0 && (
            <div className="autocomplete">
              {catalog.rows.map((item, index) => (
                <button
                  key={text(item.id) || index}
                  onClick={() =>
                    setDraft(
                      mention !== undefined
                        ? draft.replace(
                            /@[\w-]*$/,
                            `@${text(item.name) || text(item.value)} `,
                          )
                        : `/${text(item.name) || text(item.value)} `,
                    )
                  }
                >
                  <Glyph name={mention !== undefined ? "users" : "terminal"} />
                  <span>
                    {text(item.label) || text(item.name) || text(item.value)}
                  </span>
                </button>
              ))}
            </div>
          )}
        <div className="composer">
          <textarea
            ref={input}
            rows={1}
            aria-label="Message"
            autoFocus={!sessionId}
            readOnly={sending || (!sessionId && creationStarted)}
            placeholder={
              busy
                ? "Ask a follow-up or steer the task…"
                : "Ask ZeekAgent to start a task…"
            }
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void send();
              }
            }}
          />
          {!!attachments.length && (
            <div className="attachment-list">
              {attachments.map((a) => (
                <span key={text(a.id)}>
                  <Badge>{text(a.filename) || text(a.id)}</Badge>
                  <IconButton
                    icon="close"
                    label="Remove attachment"
                    disabled={sending || (!sessionId && creationStarted)}
                    onClick={() =>
                      setAttachments((current) =>
                        current.filter((item) => item.id !== a.id),
                      )
                    }
                  />
                </span>
              ))}
            </div>
          )}
          <ComposerSettings
            session={session}
            disabled={sending || (!sessionId && creationStarted)}
            onBusyChange={setUpdatingSettings}
            onDraftChange={onDraftChange}
          >
            {({ permissions, controls }) => (
              <div className="composer-toolbar">
                <div className="composer-context">
                  <IconButton
                    icon="attach"
                    label={uploading ? "Uploading…" : "Attach text or images"}
                    disabled={
                      uploading ||
                      sending ||
                      !connected ||
                      (!sessionId && creationStarted)
                    }
                    onClick={() => void attach()}
                  />
                  <span className="workspace-chip">
                    <Glyph name="folder" size={14} />
                    {session.workspace_id ? "Workspace" : "No workspace"}
                  </span>
                  {permissions}
                </div>
                <div className="composer-actions">
                  {onDraftChange && (
                    <MenuSelect
                      label="Execution mode"
                      icon="shield"
                      value={text(session.execution_mode, "trusted_local")}
                      className="execution-picker"
                      disabled={sending || creationStarted}
                      options={[
                        {
                          value: "trusted_local",
                          label: t("Trusted local"),
                          icon: "folder",
                        },
                        {
                          value: "isolated",
                          label: t("Isolated"),
                          icon: "shield",
                        },
                      ]}
                      onChange={(value) =>
                        onDraftChange({ ...session, execution_mode: value })
                      }
                    />
                  )}

                  {busy && (
                    <MenuSelect
                      label="Message action while running"
                      value={busyAction}
                      icon="right"
                      className="running-action-picker"
                      disabled={sending}
                      onChange={setBusyAction}
                      options={[
                        {
                          value: "steer",
                          label: t("Steer"),
                          description: t("Guide the active run"),
                          icon: menuControlIcons.steer,
                        },
                        {
                          value: "queue",
                          label: t("Queue"),
                          description: t("Queue a new turn"),
                          icon: menuControlIcons.queue,
                        },
                      ]}
                    />
                  )}
                  {controls}
                  {busy ? (
                    <IconButton
                      className="send-button stop-button"
                      icon="stop"
                      label="Cancel run"
                      disabled={
                        !connected || cancelling || run.status === "cancelling"
                      }
                      onClick={() => void cancel()}
                    />
                  ) : (
                    <IconButton
                      className="send-button"
                      icon="send"
                      label="Send message"
                      disabled={sendBlocked}
                      onClick={() => void send()}
                    />
                  )}
                </div>
              </div>
            )}
          </ComposerSettings>
        </div>
        {!sessionId && sending && creationStarted && !onPendingInput && (
          <p className="composer-retry-note" role="status">
            Starting your conversation…
          </p>
        )}
        {retired && (
          <p className="composer-retry-note" role="status">
            This conversation was deleted. Choose New session to start again.
          </p>
        )}
        {archiveBlocked && (
          <p className="composer-retry-note" role="status">
            Restore the archived workspace or session before starting a new
            turn.
          </p>
        )}
        {!retired && !sessionId && creationStarted && !sending && (
          <p className="composer-retry-note">
            Retry the first message to finish creating this session, or start a
            new session to change its setup.
          </p>
        )}
        <div className="composer-help">
          <span>
            <kbd>/</kbd> Commands <kbd>@</kbd> Agents
          </span>
          {busy && connected && !steeringBlocked && (
            <span className="composer-running-hint">
              {busyAction === "steer"
                ? "Press Enter to steer the running task"
                : "Press Enter to queue the next turn"}
            </span>
          )}
          <span>
            {t("Mode")}: {text(session.mode) || t("Use workspace default")} ·{" "}
            {t("Applies to new turns")}
          </span>
        </div>
      </div>
    </Localized>
  );
}
