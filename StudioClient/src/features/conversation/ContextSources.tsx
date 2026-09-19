import { useState } from "react";
import type { OperationId } from "../../contracts/operation-types";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph, type IconName } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { DataView } from "../shared/DataView";

type Group = {
  key: string;
  label: string;
  description: string;
  icon: IconName;
  operation: OperationId;
  parameter: string;
};
const groups: Group[] = [
  {
    key: "agent_sources",
    label: "System & Agent",
    description: "Agent behavior and system instructions",
    icon: "users",
    operation: "getAgent",
    parameter: "agent_id",
  },
  {
    key: "instruction_sources",
    label: "Project instructions",
    description: "Project rules loaded for this request",
    icon: "file",
    operation: "getArtifact",
    parameter: "artifact_id",
  },
  {
    key: "message_sources",
    label: "Conversation",
    description: "Messages selected from this conversation",
    icon: "text",
    operation: "getMessage",
    parameter: "message_id",
  },
  {
    key: "skill_sources",
    label: "Skills",
    description: "Skill instructions loaded for this request",
    icon: "book",
    operation: "getSkill",
    parameter: "skill_id",
  },
  {
    key: "memory_sources",
    label: "Relevant memory",
    description: "Retrieved preferences and project knowledge",
    icon: "brain",
    operation: "getMemory",
    parameter: "memory_id",
  },
];

function SourceItem({
  source,
  group,
  index,
}: {
  source: RecordValue;
  group: Group;
  index: number;
}) {
  const t = useTranslation();
  const query = useQuery(group.operation, {
    path: { [group.parameter]: text(source.id) },
  });
  const row = query.row;
  const resource = record(row.source);
  const digest =
    text(row.content_digest) || text(row.digest) || text(resource.digest);
  const matches =
    row.version === source.version && (!digest || digest === source.digest);
  const blocks = records(row.content_blocks);
  const role = text(row.role);
  const label = matches
    ? text(resource.qualified_name) ||
      text(record(row.origin).path) ||
      text(row.filename) ||
      (role === "user" ? t("You") : text(row.agent_name)) ||
      (role === "tool"
        ? t("Tool result")
        : role === "assistant"
          ? t("Assistant")
          : "")
    : "";
  const preview = matches
    ? (
        blocks
          .filter((block) => ["text", "tool_result"].includes(text(block.type)))
          .map((block) => text(block.text))
          .join(" ") ||
        blocks
          .filter((block) => block.type === "tool_call")
          .map((block) => text(block.tool_name))
          .join(", ") ||
        text(record(row.definition).description) ||
        text(row.content)
      )
        .replace(/\s+/g, " ")
        .slice(0, 240)
    : "";
  return (
    <Localized>
      <li className="context-source-item">
        <strong data-no-i18n>
          {label || `${t(group.label)} ${index + 1}`}
        </strong>
        {preview ? (
          <p data-no-i18n>{preview}</p>
        ) : (
          <p className="muted small">
            {query.loaded && !matches
              ? "This source has changed since capture. Its current contents are not shown as captured input."
              : query.error
                ? "Source details are unavailable."
                : query.loaded
                  ? "Included in this context"
                  : "Loading source details..."}
          </p>
        )}
        <details>
          <summary>Reference details</summary>
          <DataView value={source} />
        </details>
      </li>
    </Localized>
  );
}

function SourceGroup({
  group,
  sources,
}: {
  group: Group;
  sources: RecordValue[];
}) {
  const [expanded, setExpanded] = useState(false);
  const [count, setCount] = useState(8);
  return (
    <Localized>
      <section className="context-source-group">
        <button
          type="button"
          className="context-source-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          <Glyph name={group.icon} size={18} />
          <span>
            <strong>{group.label}</strong>
            <small>{group.description}</small>
          </span>
          <span className="source-count" data-no-i18n>
            {sources.length}
          </span>
          <Glyph name={expanded ? "caret" : "chevron"} size={14} />
        </button>
        {expanded && (
          <div className="context-source-content">
            {sources.length ? (
              <ul>
                {sources.slice(0, count).map((source, index) => (
                  <SourceItem
                    key={`${text(source.id)}:${source.version}`}
                    source={source}
                    group={group}
                    index={index}
                  />
                ))}
              </ul>
            ) : (
              <p className="muted small">
                No sources from this category were included.
              </p>
            )}
            {sources.length > count && (
              <Button onClick={() => setCount(count + 8)}>
                Show more sources
              </Button>
            )}
          </div>
        )}
      </section>
    </Localized>
  );
}

export function ContextSources({ context }: { context: RecordValue }) {
  return (
    <Localized>
      <section className="context-sources">
        <h4>Included sources</h4>
        <p className="muted small">
          See which messages, rules, skills and memories contributed to this
          context. Version references are available inside each source.
        </p>
        {groups.map((group) => (
          <SourceGroup
            key={`${text(context.id)}:${group.key}`}
            group={group}
            sources={records(context[group.key])}
          />
        ))}
      </section>
    </Localized>
  );
}
