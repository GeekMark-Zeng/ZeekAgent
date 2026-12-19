import { useRef, useState } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { HyperMessage, UserInstruction } from "./CoordinationTranscript";
import { providerFailures } from "../../../../../packages/client-core/hyperagent/provider-failures";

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
  replyOnly = false,
}: {
  row: RecordValue;
  epoch: string;
  openGoal?: (goal: string) => void;
  current?: boolean;
  replyOnly?: boolean;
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
      const reason = cause instanceof ServiceError ? record(cause.detail.details).reason : "";
      if (reason === "conversation_retry_route_changed") {
        setError(t("The provider or model settings changed. Switch back to the original settings or resend the message in a new conversation."));
      } else {
        setError(cause instanceof Error ? cause.message : String(cause));
      }
    } finally {
      setRetrying(false);
    }
  }
  const pending = row.status === "pending";
  const active = pending && current && connected;
  const activity = connected
    ? pendingLabels[text(row.activity)] || "Preparing a reply…"
    : "Run updates unavailable";
  const model = text(row.model_ref);
  if (replyOnly && row.status === "delegated") return null;
  return (
    <article>
      {!replyOnly && <UserInstruction row={row} status="" />}
      <HyperMessage
        as="div"
        author="assistant"
        role="group"
        aria-label="HyperAgent"
        aria-busy={active}
        sentAt={pending ? undefined : text(row.responded_at)}
        messageId={`reply-${text(row.id)}`}
        quotable={!pending}
        title={model.slice(model.indexOf("/") + 1) || undefined}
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
      </HyperMessage>
    </article>
  );
}

const failureReasons: Record<string, string> = {
  structured_validation_failed: "The model returned an unreadable decision. Retry this message.",
  ...providerFailures,
  coordination_source_changed: "The original instruction or its designated files changed.",
};
