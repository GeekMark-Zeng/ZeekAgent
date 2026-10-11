import { useQuery } from "../../state/queries";
import { text } from "../../state/records";
import { Localized, useTranslation } from "../../i18n";
import { Button } from "../../ui";

// Each loaded page stays subscribed so delivery confirmations update older
// messages as well as the newest page. Sequence cursors must always advance.
export function AgentTaskMessages({
  taskId,
  enabled,
  cursor = 0,
}: {
  taskId: string;
  enabled: boolean;
  cursor?: number;
}) {
  const t = useTranslation();
  const messages = useQuery(
    "listAgentTaskMessages",
    {
      path: { task_id: taskId },
      ...(cursor ? { query: { cursor } } : {}),
    },
    enabled,
  );
  const next = messages.row.next_cursor;
  return (
    <Localized>
      {messages.rows.map((message) => (
        <li key={text(message.id)}>
          <p data-no-i18n>{text(message.content)}</p>
          <span className="muted small">
            {t(message.delivered ? "Delivered" : "Pending delivery")}
          </span>
        </li>
      ))}
      {messages.error && (
        <li className="error-panel">
          {messages.error.message}
          <Button onClick={() => void messages.reload().catch(() => {})}>
            Retry
          </Button>
        </li>
      )}
      {typeof next === "number" && next > cursor && (
        <AgentTaskMessages taskId={taskId} enabled={enabled} cursor={next} />
      )}
    </Localized>
  );
}
