import type { ReactNode } from "react";
import { Localized } from "../../i18n";
import { Field } from "../../ui";
import { nameOf, record, text, type RecordValue } from "../../state/records";
import { schemas } from "../../contracts/schemas";
import { SchemaFields } from "../shared/SchemaFields";
import { LoadMore } from "../shared/LoadMore";
import { useWorkspaceChoices } from "../workspaces/use-workspace-choices";
import { providerProtocols } from "./provider-definition";
import { ProviderTargetFields } from "./ProviderTargetFields";
import { targetKeys } from "./provider-options";

const connectionKeys = [
  "name",
  "protocol",
  "base_url",
  "credential_ref",
  ...targetKeys,
  "cloud_identity",
];
const providerSchema = record(schemas.ProviderDefinition);
const advancedSchema = {
  ...providerSchema,
  allOf: [],
  properties: Object.fromEntries(
    Object.entries(record(providerSchema.properties)).filter(
      ([key]) => !connectionKeys.includes(key),
    ),
  ),
  required: ["model_profiles"],
};

export function ProviderCreateFields({
  value,
  onChange,
  children,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  children: ReactNode;
}) {
  const definition = record(value.definition);
  const scope = record(value.write_scope);
  const workspaces = useWorkspaceChoices(text(scope.workspace_id));
  const update = (key: string, next: unknown) =>
    onChange({ ...value, definition: { ...definition, [key]: next } });
  return (
    <Localized>
      <div className="provider-create-fields">
        <div className="form-grid">
          <Field label="Name">
            <input
              value={text(definition.name)}
              required
              autoComplete="off"
              onChange={(event) => update("name", event.target.value)}
            />
          </Field>
          <Field label="Protocol">
            <select
              value={text(definition.protocol)}
              onChange={(event) => update("protocol", event.target.value)}
            >
              {Object.entries(providerProtocols).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Base URL">
          <input
            type={
              text(definition.protocol) === "apple_foundation" ||
              text(definition.protocol) === "spendguard"
                ? "text"
                : "url"
            }
            value={text(definition.base_url)}
            required
            spellCheck={false}
            onChange={(event) => update("base_url", event.target.value)}
          />
        </Field>
        <ProviderTargetFields
          definition={definition}
          onChange={(definition) => onChange({ ...value, definition })}
        />
        {children}
        <div className="form-grid">
          <Field label="Save in">
            <select
              value={text(scope.scope, "user")}
              onChange={(event) =>
                onChange({
                  ...value,
                  write_scope:
                    event.target.value === "user"
                      ? { scope: "user" }
                      : {
                          scope: "workspace",
                          workspace_id: workspaces.rows[0]?.id || "",
                        },
                })
              }
            >
              <option value="user">User settings</option>
              <option value="workspace">Workspace settings</option>
            </select>
          </Field>
          <Field label="Enabled">
            <select
              value={String(value.enabled === true)}
              onChange={(event) =>
                onChange({ ...value, enabled: event.target.value === "true" })
              }
            >
              <option value="true">Enabled</option>
              <option value="false">Disabled</option>
            </select>
          </Field>
        </div>
        {scope.scope === "workspace" && (
          <>
            <Field label="Workspace">
              <select
                value={text(scope.workspace_id)}
                required
                onChange={(event) =>
                  onChange({
                    ...value,
                    write_scope: {
                      scope: "workspace",
                      workspace_id: event.target.value,
                    },
                  })
                }
              >
                <option value="">Choose a workspace</option>
                {workspaces.rows.map((row) => (
                  <option data-no-i18n key={text(row.id)} value={text(row.id)}>
                    {nameOf(row)}
                  </option>
                ))}
              </select>
            </Field>
            <LoadMore operation="listWorkspaces" data={workspaces.data} />
          </>
        )}
        <details className="provider-create-advanced">
          <summary>Models and advanced settings</summary>
          <p className="muted small">
            Add models now or configure them after creating the provider.
          </p>
          <SchemaFields
            schema={advancedSchema}
            label="Models and capabilities"
            value={Object.fromEntries(
              Object.entries(definition).filter(
                ([key]) => !connectionKeys.includes(key),
              ),
            )}
            onChange={(next) =>
              onChange({
                ...value,
                definition: {
                  ...Object.fromEntries(
                    Object.entries(definition).filter(([key]) =>
                      connectionKeys.includes(key),
                    ),
                  ),
                  ...record(next),
                },
              })
            }
          />
        </details>
      </div>
    </Localized>
  );
}
