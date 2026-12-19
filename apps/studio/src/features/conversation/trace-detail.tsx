import { memo, useId, useMemo, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { text, record, records, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { ContextDiagnostics } from "./ContextDiagnostics";
import { ContextSources } from "./ContextSources";
import { traceCategories, type TraceRow } from "./trace-model";
import { ReasoningDetails } from "./ReasoningActivity";
import {
  contextDiagnostic,
  contextPurpose,
  contextTools,
} from "../../../../../packages/client-core/conversation/trace-context";

const detailChunkSize = 16000;

function TraceContent({ label, value }: { label: string; value: unknown }) {
  const [limit, setLimit] = useState(detailChunkSize);
  const t = useTranslation();
  const content = useMemo(
    () => (typeof value === "string" ? value : JSON.stringify(value, null, 2)),
    [value],
  );
  if (!content) return null;
  return (
    <section className="trace-detail-section">
      <h4>{t(label)}</h4>
      <pre data-no-i18n>{content.slice(0, limit)}</pre>
      {content.length > limit && (
        <Button
          className="trace-detail-more"
          icon="down"
          iconOnly={false}
          onClick={() => setLimit((previous) => previous + detailChunkSize)}
        >
          {t("Show more detail")}
        </Button>
      )}
    </section>
  );
}

function BlockDetail({ block, label }: { block?: RecordValue; label: string }) {
  if (!block) return null;
  const hasData = block.data !== null && block.data !== undefined;
  return (
    <>
      {text(block.text) && <TraceContent label={label} value={block.text} />}
      {hasData && (
        <TraceContent
          label={text(block.text) ? "Metadata" : label}
          value={block.data}
        />
      )}
      {text(block.artifact_id) && (
        <TraceContent label="Artifact" value={block.artifact_id} />
      )}
    </>
  );
}

export function ContextDetail({ context }: { context: RecordValue }) {
  const t = useTranslation();
  const estimate = record(
    contextDiagnostic(context, "context_token_estimate")?.details,
  );
  const tools = contextTools(context);
  const details = [
    ["Purpose", t(contextPurpose(context))],
    ["Model", context.model_ref],
    ["Estimated input tokens", context.estimated_input_tokens],
    ["System instruction tokens", estimate.system_tokens],
    ["Session tokens", estimate.conversation_tokens],
    ["Tool definition tokens", estimate.tool_tokens],
    ["Response format tokens", estimate.response_format_tokens],
    ["Request output limit", context.max_output_tokens],
  ].filter(
    ([, value]) => value !== undefined && value !== null && value !== "",
  );
  return (
    <>
      <section className="trace-detail-section">
        <h4>{t("Model input")}</h4>
        <dl className="trace-context-facts">
          {details.map(([label, value]) => (
            <div key={String(label)}>
              <dt>{t(String(label))}</dt>
              <dd data-no-i18n>{String(value)}</dd>
            </div>
          ))}
        </dl>
      </section>
      {Array.isArray(context.skill_names) && context.skill_names.length > 0 && (
        <TraceContent label="Included skills" value={context.skill_names} />
      )}
      {tools &&
        (tools.length ? (
          <TraceContent label="Included tools" value={tools} />
        ) : (
          <p>{t("No tool definitions in this request.")}</p>
        ))}
      <ContextDiagnostics diagnostics={records(context.diagnostics)} />
      <ContextSources context={context} />
      <TraceContent
        label="Context diagnostics"
        value={records(context.diagnostics).filter(
          (item) => item.code !== "context_token_estimate",
        )}
      />
    </>
  );
}

export const TraceDetailRow = memo(function TraceDetailRow({
  row,
  ordinal,
  highlighted,
}: {
  row: TraceRow;
  ordinal: number;
  highlighted: boolean;
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const detailId = useId();
  const date = new Date(row.timestamp);
  const validDate = Number.isFinite(date.getTime());
  const failed = row.status === "Failed" || row.status === "Unknown effect";
  const thinking = row.category === "reasoning" && row.status === "Thinking...";
  return (
    <Localized>
      <li
        className={`trace-row trace-${row.category}${failed ? " trace-failed" : ""}${highlighted ? " trace-highlighted" : ""}`}
        data-trace-row-id={row.id}
      >
        <button
          type="button"
          className="trace-row-toggle"
          aria-label={`${t(row.title)}${row.status && !thinking ? ` · ${t(row.status)}` : ""}${row.preview ? ` · ${row.preview.slice(0, 100)}` : ""}`}
          aria-expanded={expanded}
          aria-controls={detailId}
          onClick={() => setExpanded((previous) => !previous)}
        >
          <span className="trace-row-index">{ordinal}</span>
          <span className="trace-row-category">
            {t(traceCategories[row.category])}
          </span>
          <span className="trace-row-text">
            {row.category === "tool" ||
            ["Image", "Artifact"].includes(row.title) ? (
              <strong
                className={
                  row.status === "Running" ? "activity-loading" : undefined
                }
              >
                {t(row.title)}
              </strong>
            ) : null}
            <span
              data-no-i18n
              className={thinking ? "activity-loading" : undefined}
            >
              {row.preview}
            </span>
          </span>
          {row.status && !thinking && (
            <span className="trace-row-status">{t(row.status)}</span>
          )}
          {validDate && (
            <time dateTime={row.timestamp}>
              {date.toLocaleTimeString([], { hour12: false })}
            </time>
          )}
          <Glyph name={expanded ? "caret" : "chevron"} size={13} />
        </button>
        {expanded && (
          <div id={detailId} className="trace-row-detail">
            <div className="trace-detail-metadata">
              <span>{t(row.agent)}</span>
              {row.invocationId && <code>{row.invocationId}</code>}
              {validDate && (
                <time dateTime={row.timestamp}>{date.toLocaleString()}</time>
              )}
              {row.messageId && <code>{row.messageId}</code>}
              {row.resultMessageId && <code>{row.resultMessageId}</code>}
            </div>
            <BlockDetail block={row.request} label="Arguments" />
            <BlockDetail block={row.result} label="Result" />
            {row.context && <ContextDetail context={row.context} />}
            {row.category === "reasoning" ? (
              <ReasoningDetails
                message={row.message || { id: row.messageId }}
                block={row.block || {}}
                active={thinking}
                renderBody={(body) => (
                  <TraceContent label="Reasoning" value={body} />
                )}
              />
            ) : (
              <BlockDetail
                block={row.block}
                label={traceCategories[row.category]}
              />
            )}
            {row.events.map((event) => (
              <TraceContent
                key={event.event_id}
                label="Event details"
                value={{
                  type: event.type,
                  timestamp: event.timestamp,
                  sequence: event.sequence,
                  payload: event.payload,
                }}
              />
            ))}
          </div>
        )}
      </li>
    </Localized>
  );
});
