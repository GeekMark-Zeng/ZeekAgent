import { useEffect, useState, type ReactNode } from "react";
import { useQuery } from "../../state/queries";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import "./compact-activity.css";

type ReasoningProps = {
  message: RecordValue;
  block: RecordValue;
  active: boolean;
};

export function ReasoningDetails({
  message,
  block,
  active,
  renderBody,
}: ReasoningProps & { renderBody?: (body: string) => ReactNode }) {
  const t = useTranslation();
  const inline = text(block.text);
  const details = useQuery(
    "getMessage",
    { path: { message_id: text(message.id) } },
    false,
  );
  useEffect(() => {
    if (inline || !text(message.id)) return;
    void details.reload().catch(() => {});
    if (!active) return;
    // This component exists only while explicitly expanded. Closing stops all polling.
    const timer = setInterval(
      () => void details.reload().catch(() => {}),
      1500,
    );
    return () => clearInterval(timer);
  }, [inline, active, message.id, message.status, block.block_id]);
  const stored = records(details.row.content_blocks).find(
    (item) =>
      item.type === "reasoning" &&
      (!block.block_id || item.block_id === block.block_id),
  );
  const body = inline || text(stored?.text);
  return (
    <div className="reasoning-activity-body">
      {details.error ? (
        <p role="alert">{details.error.message}</p>
      ) : body ? (
        renderBody ? (
          renderBody(body)
        ) : (
          <pre data-no-i18n>{body}</pre>
        )
      ) : (
        <p>
          {t(
            active || details.loading
              ? "Loading thinking..."
              : "This model did not return readable thinking.",
          )}
        </p>
      )}
    </div>
  );
}

export function ReasoningActivity({ message, block, active }: ReasoningProps) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  return (
    <section className="compact-activity reasoning-activity" aria-busy={active}>
      <button
        type="button"
        className="compact-activity-toggle"
        aria-label={t(active ? "Thinking..." : "Thinking")}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <Glyph name="sparkle" size={14} />
        <span
          className={`compact-activity-name${active ? " activity-loading" : ""}`}
        >
          {t(active ? "Thinking..." : "Thinking")}
        </span>
        <Glyph name={expanded ? "caret" : "chevron"} size={13} />
      </button>
      {expanded && (
        <ReasoningDetails message={message} block={block} active={active} />
      )}
    </section>
  );
}
