import { useState } from "react";
import { text, record, type RecordValue } from "../../state/records";
import { useClient } from "../../state/client-context";
import { Badge, Button, Tabs } from "../../ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { DataView } from "./DataView";
import { McpDetails } from "./McpDetails";
import { Localized } from "../../i18n";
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
              <div className="schema-heading">
                <Badge>{text(definition.type)}</Badge>
                <Badge>{text(definition.permission, "Inherited")}</Badge>
              </div>
              <p data-no-i18n>{text(definition.description)}</p>
              <MarkdownMessage text={text(definition.system_prompt)} />
              <h4>Effective tools</h4>
              <DataView value={row.effective_tools} />
              <h4>Skills and task delegation</h4>
              <DataView
                value={{
                  skills: definition.skills,
                  delegation: definition.delegation,
                  model_ref: definition.model_ref,
                }}
              />
            </>
          )}
          {kind === "skills" && (
            <>
              <div className="schema-heading">
                <h3>{text(definition.name)}</h3>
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
              <p data-no-i18n>{text(definition.description)}</p>
              <MarkdownMessage text={text(definition.body)} />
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
              <DataView
                value={{
                  status: row.status,
                  confidence: row.confidence,
                  source_ids: row.source_ids,
                  supersedes: row.supersedes,
                  source_digest: row.source_digest,
                }}
              />
            </>
          )}
          <details>
            <summary>Resource details</summary>
            <DataView value={row} />
          </details>
        </>
      )}
    </Localized>
  );
}
