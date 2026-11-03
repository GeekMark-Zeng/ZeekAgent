import { useId, useState, type ReactNode } from "react";
import type { ServiceEvent } from "../../bridge/protocol";
import { useTranslation } from "../../i18n";
import { number, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { formatRuntime } from "./RunDuration";
import "./execution-delivery.css";

export function ExecutionProcess({
  id,
  messages,
  run,
  last = true,
  verificationIncomplete,
  activeTools,
  children,
}: {
  id: string;
  messages: RecordValue[];
  run: RecordValue;
  last?: boolean;
  verificationIncomplete?: boolean;
  activeTools: ServiceEvent[];
  children?: ReactNode;
}) {
  const t = useTranslation();
  const contentId = useId();
  const storageKey = `zeek-process:${id}`;
  const [expanded, setExpanded] = useState(() => {
    try {
      return sessionStorage.getItem(storageKey) === "expanded";
    } catch {
      return false;
    }
  });
  return (
    <section className="execution-process" data-process-id={id}>
      <button
        type="button"
        className="execution-process-toggle"
        aria-label={t("Execution process")}
        aria-expanded={expanded}
        aria-controls={contentId}
        onClick={() => {
          setExpanded(!expanded);
          try {
            sessionStorage.setItem(
              storageKey,
              expanded ? "collapsed" : "expanded",
            );
          } catch {
            /* Storage is optional. */
          }
        }}
      >
        <Glyph name={expanded ? "caret" : "chevron"} size={13} />
        <Glyph name="history" size={15} />
        <span>{t("Execution process")}</span>
        {last && typeof run.elapsed_ms === "number" && (
          <span className="execution-process-duration" data-no-i18n>
            {formatRuntime(
              number(run.elapsed_ms) + number(run.prior_elapsed_ms),
            )}
          </span>
        )}
        {last && !verificationIncomplete && (
          <span className="execution-process-state">
            {t(
              run.status === "succeeded"
                ? "Completed"
                : run.status === "cancelled"
                  ? "Cancelled"
                  : run.status === "paused"
                    ? "Run paused"
                    : "Run failed",
            )}
          </span>
        )}
      </button>
      {expanded && (
        <div id={contentId} className="execution-process-content">
          <CompactConversationMessages
            messages={messages}
            activeTools={activeTools}
          />
          {children}
        </div>
      )}
    </section>
  );
}
