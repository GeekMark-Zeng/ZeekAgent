import { useState } from "react";
import { schemas } from "../../contracts/schemas";
import { resolveSchema } from "../../contracts/schema-tools";
import { Localized } from "../../i18n";
import { record, text, type RecordValue } from "../../state/records";
import { Badge, Glyph, IconButton, type IconName } from "../../ui";
import { SchemaFields } from "../shared/SchemaFields";
import { nodeKinds, type NodeKind } from "./workflow-model";

const dataFields = [
  "input_schema",
  "output_schema",
  "bindings",
  "state_writes",
];
const safetyFields = ["permission", "on_error", "timeout_seconds", "join"];
const primaryFields = [
  "prompt",
  "agent_ref",
  "model_ref",
  "server_ref",
  "tool_name",
  "workflow_ref",
  "workflow_digest",
  "rules",
  "default_to",
];

export function NodeInspector({
  id,
  node,
  isEntry,
  onChange,
  onSetEntry,
  onRemove,
}: {
  id: string;
  node: RecordValue;
  isEntry: boolean;
  onChange: (node: RecordValue) => void;
  onSetEntry: () => void;
  onRemove: () => void;
}) {
  const [json, setJson] = useState(false);
  const kind = nodeKinds[text(node.type) as NodeKind];
  if (!kind)
    return (
      <Localized>
        <div className="node-inspector-empty">
          <Glyph name={id === "END" ? "success" : "graph"} size={30} />
          <strong>{id === "END" ? "Workflow output" : "Select a node"}</strong>
          <p>
            {id === "END"
              ? "Configure workflow outputs in the Document tab."
              : "Click a node on the canvas to configure its behavior."}
          </p>
        </div>
      </Localized>
    );
  const schema = resolveSchema(schemas[kind.schema]);
  const properties = record(schema.properties);
  const common = Object.keys(properties)
    .filter((key) => !["type", ...dataFields, ...safetyFields].includes(key))
    .sort(
      (a, b) =>
        (primaryFields.includes(a) ? primaryFields.indexOf(a) : 99) -
        (primaryFields.includes(b) ? primaryFields.indexOf(b) : 99),
    );
  const groups: {
    title: string;
    icon: IconName;
    keys: string[];
    open?: boolean;
  }[] = [
    { title: "Configuration", icon: "settings", keys: common, open: true },
    { title: "Data & bindings", icon: "graph", keys: dataFields },
    { title: "Execution & safety", icon: "shield", keys: safetyFields },
  ];
  return (
    <Localized>
      <header className="node-inspector-header">
        <span className="node-inspector-avatar">
          <Glyph name={kind.icon} size={22} />
        </span>
        <div className="node-inspector-title">
          <span className="eyebrow">NODE PROPERTIES</span>
          <h3>{kind.label}</h3>
        </div>
        <IconButton
          icon={json ? "settings" : "code"}
          label={json ? "Use form" : "Edit node JSON"}
          onClick={() => setJson(!json)}
        />
      </header>
      <div className="node-identity">
        <div>
          <span>Node ID</span>
          <code data-no-i18n>{id}</code>
        </div>
        <div className="node-identity-actions">
          {isEntry ? (
            <Badge tone="blue">Entry node</Badge>
          ) : (
            <IconButton
              icon="play"
              label="Set entry node"
              onClick={onSetEntry}
            />
          )}
          <IconButton
            icon="trash"
            className="icon-button node-remove"
            label="Remove node"
            onClick={onRemove}
          />
        </div>
      </div>
      <div className="node-inspector-body">
        {json ? (
          <SchemaFields
            schema={{ type: "object" }}
            value={node}
            onChange={(next) => onChange(record(next))}
            label="Node JSON"
          />
        ) : (
          groups.map((group) => {
            const keys = group.keys.filter((key) =>
              Object.hasOwn(properties, key),
            );
            if (!keys.length) return null;
            const groupValue = Object.fromEntries(
              Object.entries(node).filter(([key]) => keys.includes(key)),
            );
            return (
              <details
                className="node-property-group"
                key={group.title}
                open={group.open}
              >
                <summary>
                  <Glyph name={group.icon} size={16} />
                  <span>{group.title}</span>
                  <Glyph name="chevron" size={13} />
                </summary>
                <div className="node-property-fields">
                  <SchemaFields
                    schema={{
                      type: "object",
                      properties: Object.fromEntries(
                        keys.map((key) => [key, properties[key]]),
                      ),
                      required: keys.filter(
                        (key) =>
                          key === "prompt" ||
                          ((schema.required as string[]) || []).includes(key),
                      ),
                    }}
                    value={groupValue}
                    onChange={(next) =>
                      onChange({
                        ...Object.fromEntries(
                          Object.entries(node).filter(
                            ([key]) => !keys.includes(key),
                          ),
                        ),
                        ...record(next),
                      })
                    }
                    label={group.title}
                  />
                </div>
              </details>
            );
          })
        )}
      </div>
      <p className="node-inspector-hint">
        <Glyph name="shield" size={14} />
        <span>Node permissions stay within the workflow permissions.</span>
      </p>
    </Localized>
  );
}
