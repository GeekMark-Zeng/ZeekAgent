import { memo, useState } from "react";
import { CodeBlock } from "../../MarkdownMessage";
import { Glyph, type IconName } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { record, text, type RecordValue } from "../../state/records";

const tools: Record<string, [string, IconName]> = {
  read_file: ["Read file", "file"],
  write_file: ["Write file", "edit"],
  list_directory: ["List directory", "folder"],
  search_files: ["Search files", "search"],
  run_shell: ["Run shell", "terminal"],
  read_artifact: ["Read artifact", "files"],
  use_skill: ["Use skill", "book"],
};

export const ToolCallCard = memo(function ToolCallCard({
  block,
  streaming,
}: {
  block: RecordValue;
  streaming: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const t = useTranslation();
  const result = block.type === "tool_result";
  const data = record(block.data);
  const name = text(block.tool_name) || text(block.type);
  const [label, icon] = tools[name] || [name, "plug"];
  const failed = ["error", "failed"].includes(text(data.status));
  const succeeded = ["success", "succeeded", "completed"].includes(
    text(data.status),
  );
  const status = result
    ? failed
      ? "Failed"
      : succeeded
        ? "Succeeded"
        : "Result received"
    : streaming
      ? "Preparing"
      : "Requested";
  const detail = result
    ? text(block.text)
    : text(data.command) || text(data.path) || text(data.query);
  const preview = detail.trim().split("\n")[0]?.slice(0, 180);
  return (
    <Localized>
      <div className={`tool-card ${failed ? "failed" : ""}`}>
        <button
          type="button"
          className="tool-card-toggle"
          aria-label={`${t(label)} · ${t(status)}`}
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
            <strong>{t(label)}</strong>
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
        </button>
        {preview && (
          <p className="tool-card-preview" data-no-i18n>
            {preview}
          </p>
        )}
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
