import { useMemo, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  records,
  text,
  number,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { request, uploadFile } from "../../bridge/channel-client";
import { Glyph, IconButton, Badge } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { ComposerSettings } from "./ComposerSettings";
import { MenuSelect } from "../shared/MenuSelect";
import { menuControlIcons } from "../shared/menu-control-icons";
const drafts = new Map<string, string>();
export function Composer({
  session,
  run,
  onRun,
}: {
  session: RecordValue;
  run: RecordValue;
  onRun: (id: string) => void;
}) {
  const { api, notice, openAction } = useClient();
  const sessionId = text(session.id);
  const t = useTranslation();
  const [updatingSettings, setUpdatingSettings] = useState(false);
  const [draft, setDraftValue] = useState(() => drafts.get(sessionId) || "");
  const setDraft = (value: string) => {
    setDraftValue(value);
    drafts.set(sessionId, value);
  };
  const [attachments, setAttachments] = useState<RecordValue[]>([]);
  const [busyAction, setBusyAction] = useState("steer");
  const [sending, setSending] = useState(false);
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
  const commandName = draft.trim().split(/\s+/)[0].slice(1);
  const mention = draft.match(/@([\w-]*)$/)?.[1];
  const catalog = useQuery(
    "getCatalog",
    {
      path: { kind: mention !== undefined ? "agents" : "commands" },
      query: { session_id: sessionId, query: mention ?? commandName },
    },
    mention !== undefined || draft.startsWith("/"),
  );
  const requestId = useMemo(
    () => crypto.randomUUID(),
    [
      draft,
      attachments,
      busyAction,
      sessionId,
      session.mode,
      session.model_ref,
      run.version,
    ],
  );
  const send = async () => {
    if (sending || updatingSettings || (!draft.trim() && !attachments.length))
      return;
    setSending(true);
    try {
      if (draft.trim().startsWith("/")) {
        const [name, ...rest] = draft.trim().slice(1).split(/\s+/);
        const args =
          name === "model"
            ? { model_ref: rest.join(" ") }
            : rest.length
              ? { command: rest.join(" ") }
              : {};
        openAction({
          operation: "executeCommand",
          initial: {
            name,
            args,
            session_id: sessionId,
            expected_version: number(session.version, 1),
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
      const steering = busy && busyAction === "steer";
      const response = steering
        ? await request("submitRunInput", {
            requestId,
            path: { run_id: text(run.id) },
            headers: versionHeaders(run),
            body: {
              kind: "steer",
              input,
              expected_generation: number(run.generation, 1),
            },
          })
        : await request("createTurn", {
            requestId,
            path: { session_id: sessionId },
            body: {
              input,
              mode: session.mode,
              model_ref: session.model_ref ?? null,
              busy_action: busy ? "queue" : "reject",
            },
          });
      const accepted = record(response.data);
      if (accepted.run_id && !busy) onRun(text(accepted.run_id));
      setDraft("");
      setAttachments([]);
      api.refresh();
      if (steering) notice("Guidance accepted; waiting for a safe boundary.");
      else if (busy) notice("Turn queued.");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setSending(false);
    }
  };
  const attach = async () => {
    setUploading(true);
    try {
      const response = await uploadFile("message", sessionId);
      setAttachments((current) => [...current, record(response.data)]);
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setUploading(false);
    }
  };
  const cancel = async () => {
    try {
      await request("cancelRun", {
        path: { run_id: text(run.id) },
        headers: versionHeaders(run),
        body: {
          expected_version: number(run.version),
          expected_generation: number(run.generation),
        },
      });
      api.refresh();
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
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
            aria-label="Message"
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
          <div className="composer-toolbar">
            <div className="composer-context">
              <IconButton
                icon="attach"
                label={uploading ? "Uploading…" : "Attach text or images"}
                disabled={uploading}
                onClick={() => void attach()}
              />
              <span className="workspace-chip">
                <Glyph name="shield" size={14} />
                {session.workspace_id ? "Workspace" : "No workspace"}
              </span>
            </div>
            <div className="composer-actions">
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
              <ComposerSettings
                session={session}
                disabled={sending}
                onBusyChange={setUpdatingSettings}
              />
              {busy && (
                <IconButton
                  icon="stop"
                  label="Cancel run"
                  onClick={() => void cancel()}
                />
              )}
              <IconButton
                className="send-button"
                icon="send"
                label="Send message"
                disabled={
                  sending ||
                  updatingSettings ||
                  uploading ||
                  (!draft.trim() && !attachments.length) ||
                  (busy &&
                    busyAction === "steer" &&
                    ["queued", "cancelling", "recovery_required"].includes(
                      text(run.status),
                    ))
                }
                onClick={() => void send()}
              />
            </div>
          </div>
        </div>
        <div className="composer-help">
          <span>
            <kbd>/</kbd> Commands <kbd>@</kbd> Agents
          </span>
          <span>{text(session.mode)} · applies to next turn</span>
        </div>
      </div>
    </Localized>
  );
}
