import { useEffect, useState } from "react";
import { useQuery } from "../../state/queries";
import { records, text, type RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { Glyph } from "../../ui";
import { ActivityIndicator } from "./ActivityIndicator";

type ReasoningProps = {
  message: RecordValue;
  block: RecordValue;
  active: boolean;
};

export function ReasoningDetails({ message, block, active }: ReasoningProps) {
  const t = useTranslation();
  const inline = text(block.text);
  const details = useQuery(
    "getMessage",
    { path: { message_id: text(message.id) } },
    false,
  );
  useEffect(() => {
    if (inline) return;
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
        <pre data-no-i18n>{body}</pre>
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
        aria-label={t("Thinking")}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        {active ? (
          <ActivityIndicator tool />
        ) : (
          <Glyph name="sparkle" size={14} />
        )}
        <span className="compact-activity-name">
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
