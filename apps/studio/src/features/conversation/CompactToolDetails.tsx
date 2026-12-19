import { CodeBlock } from "../../MarkdownMessage";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";

export function CompactToolDetails({ block }: { block: RecordValue }) {
  const t = useTranslation();
  const result = block.type === "tool_result";
  return (
    <section className="compact-tool-details">
      <div className="small muted">
        {t(result ? "Tool result" : "Tool call")}
      </div>
      {!!block.text && <CodeBlock code={text(block.text)} />}
      {block.data !== undefined && block.data !== null && (
        <CodeBlock language="json" code={JSON.stringify(block.data, null, 2)} />
      )}
    </section>
  );
}
