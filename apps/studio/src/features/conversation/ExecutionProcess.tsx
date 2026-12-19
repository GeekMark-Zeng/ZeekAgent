import { useId, useState, type ReactNode } from "react";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { formatRuntime } from "./RunDuration";
import "./execution-delivery.css";

const processStates: Record<string, string> = {
  succeeded: "Completed",
  failed: "Run failed",
  cancelled: "Cancelled",
  paused: "Run paused",
  recovery_required: "Recovery required",
};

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
  const stateLabel =
    last && !verificationIncomplete && processStates[text(run.status)];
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
        aria-describedby={stateLabel ? contentId + "-state" : undefined}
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
        {stateLabel && (
          <span id={contentId + "-state"} className="execution-process-state">
            {t(stateLabel)}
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
