import { useId, useRef, useState } from "react";
import { ServiceError } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { captureConnection } from "../../../../../packages/client-core/service-scope";
import { Button, IconButton } from "../../../../../packages/design-system/ui";
import { useDialogPortal } from "../shared/overlay-suspension";

export function DeleteConversationDialog({
  chat, epoch, close, removed,
}: {
  chat: RecordValue;
  epoch: string;
  close: () => void;
  removed: (id: string) => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const latest = useRef(client);
  latest.current = client;
  const panel = useRef<HTMLElement>(null);
  const heading = useId();
  const requestKey = useRef("");
  const busy = useRef(false);
  const [deleting, setDeleting] = useState(false);
  const [changed, setChanged] = useState(false);
  const [error, setError] = useState("");
  const dismiss = () => { if (!busy.current) close(); };
  const portal = useDialogPortal(panel, dismiss);
  const identity = text(chat.id), stamp = text(chat.updated_at);

  async function remove() {
    if (busy.current || !identity || !stamp || changed) return;
    busy.current = true;
    setDeleting(true);
    setError("");
    requestKey.current ||= crypto.randomUUID();
    const sameConnection = captureConnection(client);
    try {
      await client.api.mutate("deleteHyperConversation", {
        path: { conversation_id: identity },
        query: { database_epoch: epoch, updated_at: stamp },
        headers: { "Idempotency-Key": requestKey.current },
      });
      if (sameConnection(latest.current)) {
        removed(identity);
        close();
      }
    } catch (failure) {
      if (!sameConnection(latest.current)) return;
      const reason = failure instanceof ServiceError ? record(failure.detail.details).reason : "";
      if (reason === "coordination_conversation_busy") {
        setError(t("Wait for the work to finish or stop it safely before deleting this conversation."));
      } else if (reason === "coordination_conversation_changed") {
        setChanged(true);
        client.api.refresh("listHyperConversations");
        setError(t("The conversation changed. Reopen the confirmation to review it."));
      } else {
        setError(failure instanceof Error ? failure.message : String(failure));
      }
    } finally {
      busy.current = false;
      setDeleting(false);
    }
  }

  return portal(<div className="modal-backdrop" onMouseDown={event => {
    if (event.target === event.currentTarget) dismiss();
  }}>
    <section ref={panel} className="modal hyper-delete-conversation" role="dialog"
      aria-modal="true" aria-labelledby={heading}>
      <header>
        <h2 id={heading}>{t("Delete conversation")}</h2>
        <IconButton icon="close" label="Close" disabled={deleting} onClick={dismiss} />
      </header>
      <div className="modal-body">
        <strong data-no-i18n>{text(chat.topic || chat.title)}</strong>
        <p>{t("This removes the conversation and its goals from HyperAgent. Workspace conversations, project files, and exported reports are kept.")}</p>
        {error && <p role="alert" className="hyper-read-error">{error}</p>}
      </div>
      <footer>
        <Button data-autofocus onClick={dismiss} disabled={deleting}>Cancel</Button>
        <Button icon="trash" danger onClick={() => void remove()} disabled={deleting || changed || !stamp}>
          {t(deleting ? "Deleting…" : "Delete conversation")}
        </Button>
      </footer>
    </section>
  </div>);
}
