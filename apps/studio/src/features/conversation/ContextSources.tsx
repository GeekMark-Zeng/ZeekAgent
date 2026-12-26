import { useState } from "react";
import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { toolPresentation } from "./tool-presentation";
import { DataView } from "../shared/DataView";

type Group = {
  key: string;
  label: string;
  description: string;
  icon: IconName;
  operation: OperationId;
  parameter: string;
  session?: string;
  reasons?: Map<string, string>;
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
    label: "Session",
    description: "Messages selected from this session",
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
  const [reading, setReading] = useState(false);
  const query = useQuery(group.operation, {
    path: { [group.parameter]: text(source.id) },
  });
  const row = query.row;
  const resource = record(row.source);
  const digest =
    text(row.content_digest) || text(row.digest) || text(resource.digest);
  const reason = group.reasons?.get(text(source.id));
  const matches =
    row.version === source.version &&
    (group.session
      ? row.id === source.id &&
        row.session_id === group.session &&
        !!digest &&
        digest === source.digest
      : !digest || digest === source.digest);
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
  const original = matches
    ? blocks
        .filter((block) => ["text", "tool_result"].includes(text(block.type)))
        .map((block) => text(block.text))
        .join(" ") ||
      blocks
        .filter((block) => block.type === "tool_call")
        .map((block) => t(toolPresentation(text(block.tool_name), block)[0]))
        .join(", ") ||
      text(record(row.definition).description) ||
      text(row.content)
    : "";
  const excerpt = reason ? original.replace(/^[-=_]{6,}\r?\n/, "") : original;
  const preview = excerpt.replace(/\s+/g, " ").slice(0, 240);
  return (
    <Localized>
      <li className="context-source-item">
        <strong data-no-i18n>
          {label || `${t(group.label)} ${index + 1}`}
        </strong>
        {reason && <span className="working-source-note">{t(reason)}</span>}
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
        {reason ? (
          original && (original.length > 240 || original.includes("\n")) ? (
            <details onToggle={(event) => setReading(event.currentTarget.open)}>
              <summary>View original text</summary>
              {reading && (
                <pre className="working-source-text" data-no-i18n>
                  {original}
                </pre>
              )}
            </details>
          ) : null
        ) : (
          <details>
            <summary>Reference details</summary>
            <DataView value={source} />
          </details>
        )}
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

const reasons = new Map([
  ["duplicate_result", "Repeated result"],
  ["earlier_success", "Earlier successful command"],
  ["checked_phase", "Exploration before a successful check"],
  ["archived", "Archived by the agent"],
  ["summarized", "Summarized by the agent"],
  ["instruction", "Current user instruction"],
  ["protected_result", "Protected tool result"],
  ["pinned", "Pinned by the agent"],
  ["restored", "Restored by the agent"],
]);
const archived = new Set([
  "archived",
  "summarized",
  "duplicate_result",
  "earlier_success",
  "checked_phase",
]);

export function WorkingSources({ context }: { context: RecordValue }) {
  const session = text(context.session_id);
  const working = records(context.diagnostics).find(
    (item) => item.code === "working_context",
  );
  const details = record(working?.details);
  const states = record(details.source_states);
  if (!session || !Object.keys(states).length) return null;
  const grouped: Group[] = [
    {
      key: "archived",
      icon: "archive",
      label: "Archived observations",
      description: "Original results behind references and summaries",
      operation: "getMessage",
      parameter: "message_id",
      session,
      reasons: new Map(),
    },
    {
      key: "kept",
      icon: "shield",
      label: "Retained sources",
      description: "Instructions and results kept in the current input",
      operation: "getMessage",
      parameter: "message_id",
      session,
      reasons: new Map(),
    },
  ];
  const sources = records(context.message_sources);
  for (const [index, source] of sources.entries()) {
    const state = text(states[index]);
    const reason = reasons.get(state);
    if (reason && text(source.id)) {
      grouped[archived.has(state) ? 0 : 1].reasons?.set(
        text(source.id),
        reason,
      );
    }
  }
  return (
    <Localized>
      {grouped.map((group) =>
        group.reasons?.size ? (
          <SourceGroup
            key={`${text(context.id)}:${group.key}`}
            group={group}
            sources={sources
              .filter((source) => group.reasons?.has(text(source.id)))
              .reverse()}
          />
        ) : null,
      )}
      {details.source_sampled === true && (
        <p className="muted small">
          Showing up to 12 recent messages for each reason.
        </p>
      )}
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
        <WorkingSources context={context} />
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
