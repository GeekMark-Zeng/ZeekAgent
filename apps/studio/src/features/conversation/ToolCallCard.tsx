import { memo, useState } from "react";
import { CodeBlock } from "../../MarkdownMessage";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";

import { commandPresentation, toolPresentation } from "./tool-presentation";
import { toolResultPresentation } from "../../../../../packages/client-core/conversation/tool-result-status";

export const ToolCallCard = memo(function ToolCallCard({
  block,
  streaming,
  running = false,
}: {
  block: RecordValue;
  streaming: boolean;
  running?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const t = useTranslation();
  const result = block.type === "tool_result";
  const data = record(block.data);
  const name = text(block.tool_name) || text(block.type);
  const [label, icon] = toolPresentation(name, block);
  const active = (running || streaming) && !result;
  const { status: resultStatus, reason } = toolResultPresentation(block);
  const failed = ["error", "failed"].includes(resultStatus);
  const succeeded = ["success", "succeeded", "completed"].includes(
    resultStatus,
  );
  const status = result
    ? failed
      ? "Failed"
      : succeeded
        ? "Succeeded"
        : "Result received"
    : running
      ? "Running"
      : streaming
        ? "Preparing"
        : "Requested";
  const detail = result
    ? text(block.text)
    : commandPresentation(data)?.preview || text(data.path) || text(data.query);
  const preview = reason ? t(reason) : detail.trim().split("\n")[0]?.slice(0, 180);
  return (
    <Localized>
      <div
        className={`tool-card ${failed ? "failed" : ""} ${active ? "active" : ""}`}
      >
        <button
          type="button"
          className="tool-card-toggle"
          aria-label={`${t(label)} · ${t(status)}`}
          aria-description={reason ? t(reason) : undefined}
          aria-expanded={expanded}
          onClick={() => setExpanded((value) => !value)}
        >
          <span className="tool-card-icon">
            <Glyph name={icon} size={18} />
          </span>
          <span className="tool-card-heading">
            <span className="tool-card-kind">
              {result ? "Tool result" : "Tool call"}
            </span>
            <strong className={active ? "activity-loading" : undefined}>
              {t(label)}
            </strong>
          </span>
          <span
            className={`tool-card-status ${failed ? "failed" : succeeded ? "succeeded" : ""}`}
          >
            <Glyph
              name={failed ? "warning" : succeeded ? "check" : "clock"}
              size={13}
            />
            {status}
          </span>
          <Glyph name={expanded ? "caret" : "chevron"} size={14} />
          {preview && (
            <span className="tool-card-preview" data-readable={reason ? true : undefined} data-no-i18n>
              {preview}
            </span>
          )}
        </button>
        {expanded && (
          <div className="tool-card-body">
            <code className="muted small" data-no-i18n>
              {name}
            </code>
            {result && !!block.text && <CodeBlock code={text(block.text)} />}
            {block.data !== null && block.data !== undefined ? (
              <CodeBlock
                language="json"
                code={JSON.stringify(block.data, null, 2)}
              />
            ) : !result && !!block.text ? (
              <CodeBlock language="json" code={text(block.text)} />
            ) : null}
          </div>
        )}
      </div>
    </Localized>
  );
});
