import { useState, type ReactNode } from "react";
import { text, record, type RecordValue } from "../../../../../packages/client-core/records";
import { useClient } from "../../state/client-context";
import { Button, Tabs } from "../../../../../packages/design-system/ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { DataView } from "./DataView";
import { McpDetails } from "./McpDetails";
import { Localized } from "../../../../../packages/design-system/i18n";
import { AgentFacts, MemoryFacts, PluginFacts, SkillFacts } from "./ResourceFacts";

function ResourceSection({ title, children }: { title: string; children: ReactNode }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <Localized>
      <details className="resource-section" onToggle={(event) => setExpanded(event.currentTarget.open)}>
        <summary>{title}</summary>
        {expanded && <div className="resource-section-content">{children}</div>}
      </details>
    </Localized>
  );
}

export function CatalogDetails({ kind, row }: { kind: string; row: RecordValue }) {
  const { openAction } = useClient();
  const [tab, setTab] = useState("Overview");
  if (kind === "mcp") return <McpDetails server={row} />;
  const definition = record(row.definition);
  return (
    <Localized>
      <Tabs items={["Overview", "Source", "Diagnostics"]} value={tab} onChange={setTab} />
      {tab === "Source" ? (
        <DataView
          value={{
            source: row.source ?? (row.scope ? { scope: row.scope, scope_id: row.scope_id } : undefined),
            source_ids: row.source_ids,
            overridden_sources: row.overridden_sources,
            resource_paths: row.resource_paths,
          }}
        />
      ) : tab === "Diagnostics" ? (
        Array.isArray(row.diagnostics) && row.diagnostics.length ? (
          <DataView value={row.diagnostics} />
        ) : (
          <p className="muted">No diagnostics.</p>
        )
      ) : (
        <>
          {kind === "agents" && (
            <>
              {!!definition.description && <p data-no-i18n>{text(definition.description)}</p>}
              <AgentFacts row={row} />
              {!!definition.system_prompt && (
                <ResourceSection title="System prompt">
                  <MarkdownMessage text={text(definition.system_prompt)} />
                </ResourceSection>
              )}
            </>
          )}
          {kind === "skills" && (
            <>
              <div className="schema-heading">
                <p data-no-i18n>{text(definition.description)}</p>
                <Button
                  icon="check"
                  iconOnly={false}
                  onClick={() =>
                    openAction({
                      operation: "validateSkill",
                      initial: { definition },
                    })
                  }
                >
                  Validate
                </Button>
              </div>
              <SkillFacts definition={definition} />
              <ResourceSection title="Instructions">
                <MarkdownMessage text={text(definition.body)} />
              </ResourceSection>
              {record(row.source).writable === false && (
                <p className="inline-notice">
                  This skill definition is read-only. You can change its enabled state or create an editable
                  override.
                </p>
              )}
              <p className="muted small">
                Skill content is loaded when used. Disabling a skill affects new runs; existing runs keep
                their frozen skill set.
              </p>
              <ResourceSection title="Metadata">
                <DataView
                  value={{
                    when_to_use: definition.when_to_use,
                    allowed_tools: definition.allowed_tools,
                    license: definition.license,
                    compatibility: definition.compatibility,
                    metadata: definition.metadata,
                    resource_paths: row.resource_paths,
                  }}
                />
              </ResourceSection>
            </>
          )}
          {kind === "plugins" && <PluginFacts row={row} />}
          {kind === "memories" && (
            <>
              <MarkdownMessage text={text(row.content)} />
              <MemoryFacts row={row} />
              <ResourceSection title="Metadata">
                <DataView
                  value={{
                    status: row.status,
                    confidence: row.confidence,
                    source_ids: row.source_ids,
                    supersedes: row.supersedes,
                    source_digest: row.source_digest,
                  }}
                />
              </ResourceSection>
            </>
          )}
          <ResourceSection title="Resource details">
            <DataView value={row} />
          </ResourceSection>
        </>
      )}
    </Localized>
  );
}
