import { useRef, useState } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { CoordinatorSignature, UserInstruction } from "./CoordinationTranscript";

export function ConversationTurn({ row, epoch, openGoal }: {
  row: RecordValue; epoch: string; openGoal?: (goal: string) => void;
}) {
  const { api } = useClient();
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
        headers: { "Idempotency-Key": retryKey.current }, body: { database_epoch: epoch },
      });
      retryKey.current = "";
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setRetrying(false);
    }
  }
  return <article className="hyper-turn">
    <UserInstruction row={row} status="" />
    <div role="group" className="hyper-message hyper-response" aria-label="HyperAgent">
      {row.status === "pending" ? <p className="hyper-muted" role="status">{t("Preparing a reply…")}</p>
        : row.status === "failed" ? <div role="alert" className="hyper-read-error">
          {t("HyperAgent could not answer this message.")} {error || t(failureReasons[text(row.reason)] || text(row.reason))}
          <Button icon="refresh" disabled={retrying} onClick={() => void retry()}>Retry</Button>
        </div>
        : row.status === "delegated" ? <button type="button" className="text-button" onClick={() => openGoal?.(text(row.objective_id))}>
          <Glyph name="goal" size={14} />{t("Open objective")}
        </button> : <MarkdownMessage text={text(row.reply)} />}
      {!!row.responded_at && <CoordinatorSignature model={text(row.model_ref)} instant={text(row.responded_at)} />}
    </div>
  </article>;
}

const failureReasons: Record<string, string> = {
  model_not_configured: "Choose a coordination model, then retry.",
  coordination_source_changed: "The original instruction or its designated files changed.",
};
