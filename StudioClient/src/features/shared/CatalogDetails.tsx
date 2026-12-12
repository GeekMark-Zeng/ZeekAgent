import { useState, type ReactNode } from "react";
import { text, record, type RecordValue } from "../../state/records";
import { useClient } from "../../state/client-context";
import { Badge, Button, Tabs } from "../../ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { DataView } from "./DataView";
import { McpDetails } from "./McpDetails";
import { Localized } from "../../i18n";
import { permissionLabels } from "./permission-options";

const agentTypes = new Map([["main", "Main agent"], ["sub", "Subagent"]]);

function ResourceSection({ title, children }: { title: string; children: ReactNode }) {
  const [expanded, setExpanded] = useState(false);
  return (
    <Localized>
      <details className="resource-section" onToggle={event => setExpanded(event.currentTarget.open)}>
        <summary>{title}</summary>
        {expanded && <div className="resource-section-content">{children}</div>}
      </details>
    </Localized>
  );
}

export function CatalogDetails({
  kind,
  row,
}: {
  kind: string;
  row: RecordValue;
}) {
  const { openAction } = useClient();
  const [tab, setTab] = useState("Overview");
  if (kind === "mcp") return <McpDetails server={row} />;
  const definition = record(row.definition);
  const permission = text(definition.permission);
  const agentType = text(definition.type);
  return (
    <Localized>
      <Tabs
        items={["Overview", "Source", "Diagnostics"]}
        value={tab}
        onChange={setTab}
      />
      {tab === "Source" ? (
        <DataView
          value={{
            source: row.source,
            overridden_sources: row.overridden_sources,
            resource_paths: row.resource_paths,
          }}
        />
      ) : tab === "Diagnostics" ? (
        <DataView value={row.diagnostics || []} />
      ) : (
        <>
          {kind === "agents" && (
            <>
              <div className="agent-summary">
                <Badge tone="blue">{agentTypes.get(agentType) || agentType}</Badge>
                <span>
                  Permission ceiling
                  <strong>{permissionLabels[permission] || permission || "Inherited"}</strong>
                </span>
              </div>
              <p data-no-i18n>{text(definition.description)}</p>
              {!!definition.system_prompt && (
                <ResourceSection title="System prompt">
                  <MarkdownMessage text={text(definition.system_prompt)} />
                </ResourceSection>
              )}
              <ResourceSection title="Effective tools">
                <DataView value={row.effective_tools} />
              </ResourceSection>
              <ResourceSection title="Skills and task delegation">
                <DataView
                  value={{
                    skills: definition.skills,
                    delegation: definition.delegation,
                    model_ref: definition.model_ref,
                  }}
                />
              </ResourceSection>
            </>
          )}
          {kind === "skills" && (
            <>
              <div className="schema-heading">
                <p data-no-i18n>{text(definition.description)}</p>
                <Button
                  icon="check"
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
              <ResourceSection title="Instructions">
                <MarkdownMessage text={text(definition.body)} />
              </ResourceSection>
              {record(row.source).writable === false && (
                <p className="inline-notice">
                  This skill definition is read-only. You can change its enabled
                  state or create an editable override.
                </p>
              )}
              <p className="muted small">
                Skill content is loaded when used. Disabling a skill affects new
                runs; existing runs keep their frozen skill set.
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
          {kind === "plugins" && (
            <>
              <div className="schema-heading">
                <Badge>{text(row.status)}</Badge>
                <Badge>{text(row.package_version)}</Badge>
              </div>
              <h4>Installed components</h4>
              <DataView value={{ items: row.components }} />
            </>
          )}
          {kind === "memories" && (
            <>
              <div className="schema-heading">
                <Badge>{text(row.category)}</Badge>
                <Badge>{text(row.scope)}</Badge>
                {row.never_forget === true && (
                  <Badge tone="blue">Never forget</Badge>
                )}
              </div>
              <MarkdownMessage text={text(row.content)} />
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
