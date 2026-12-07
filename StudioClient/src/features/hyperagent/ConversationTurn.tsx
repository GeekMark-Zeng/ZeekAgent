import { useRef, useState } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { ConversationMessage } from "../conversation/ConversationMessage";
import { CoordinatorSignature, UserInstruction } from "./CoordinationTranscript";

const pendingLabels: Record<string, string> = {
  queued: "Queued for execution...",
  running: "Thinking...",
  cancelling: "Stopping",
};

export function ConversationTurn({
  row,
  epoch,
  openGoal,
  current = true,
}: {
  row: RecordValue;
  epoch: string;
  openGoal?: (goal: string) => void;
  current?: boolean;
}) {
  const { api, connected } = useClient();
  const t = useTranslation();
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState(false);
  const retryKey = useRef("");
  async function retry() {
    if (retrying) return;
    setRetrying(true);
    setError("");
    retryKey.current ||= crypto.randomUUID();
    try {
      await api.mutate("retryHyperConversationTurn", {
        path: { conversation_id: text(row.conversation_id), turn_id: text(row.id) },
        headers: { "Idempotency-Key": retryKey.current },
        body: { database_epoch: epoch },
      });
      retryKey.current = "";
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setRetrying(false);
    }
  }
  const pending = row.status === "pending";
  const active = pending && current && connected;
  const activity = connected
    ? pendingLabels[text(row.activity)] || "Preparing a reply…"
    : "Run updates unavailable";
  return (
    <article>
      <UserInstruction row={row} status="" />
      <ConversationMessage
        as="div"
        author="assistant"
        role="group"
        aria-label="HyperAgent"
        aria-busy={active}
        data-message-id={`reply-${text(row.id)}`}
        footer={
          !!row.responded_at && (
            <CoordinatorSignature model={text(row.model_ref)} instant={text(row.responded_at)} />
          )
        }
      >
        {pending ? (
          <ActivityStatus
            label={t(activity)}
            running={active}
            icon={row.activity === "queued" ? "clock" : "sparkle"}
          />
        ) : row.status === "failed" ? (
          <div role="alert" className="hyper-read-error">
            {t("HyperAgent could not answer this message.")}{" "}
            {error || t(failureReasons[text(row.reason)] || text(row.reason))}
            <Button icon="refresh" disabled={retrying} onClick={() => void retry()}>
              Retry
            </Button>
          </div>
        ) : row.status === "delegated" ? (
          <button type="button" className="text-button" onClick={() => openGoal?.(text(row.objective_id))}>
            <Glyph name="goal" size={14} />
            {t("Open objective")}
          </button>
        ) : (
          <>
            <MarkdownMessage text={text(row.reply)} />
            {current && row.reason === "undispatched_work_order" && (
              <Button icon="refresh" disabled={retrying || !connected} onClick={() => void retry()}>
                Retry dispatch
              </Button>
            )}
            {error && <div role="alert">{error}</div>}
          </>
        )}
      </ConversationMessage>
    </article>
  );
}

const failureReasons: Record<string, string> = {
  structured_validation_failed: "The model returned an unreadable decision. Retry this message.",
  model_not_configured: "Choose a coordination model, then retry.",
  coordination_source_changed: "The original instruction or its designated files changed.",
};
