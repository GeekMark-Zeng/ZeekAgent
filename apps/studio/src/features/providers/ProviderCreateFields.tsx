import type { ReactNode } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { nameOf, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { schemas } from "../../../../../packages/client-sdk/generated/schemas";
import { SchemaFields } from "../shared/SchemaFields";
import { LoadMore } from "../shared/LoadMore";
import { useWorkspaceChoices } from "../workspaces/use-workspace-choices";
import { providerProtocols } from "../../../../../packages/client-core/providers/provider-definition";
import { useClient } from "../../state/client-context";
import { ProviderTargetFields } from "./ProviderTargetFields";
import { ModelProviderContext } from "./ModelProfileFields";
import { modelDefaults } from "../../../../../packages/client-core/providers/model-defaults";
import { targetKeys } from "../../../../../packages/client-core/providers/provider-options";
import { ProviderSelect } from "./ProviderSelect";
import type { WriteScope } from "../../../../../packages/client-sdk/generated/models/WriteScope";

const connectionKeys = [
  "name",
  "protocol",
  "base_url",
  "credential_ref",
  "sdk_runtime_ref",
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
  editing = false,
  scopeMigration,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  children: ReactNode;
  editing?: boolean;
  scopeMigration?: {
    disabled: boolean;
    hint?: string;
    onSelect: (scope: WriteScope) => void;
  };
}) {
  const { serviceConnection } = useClient();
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
            <ProviderSelect
              label="Protocol"
              icon="plug"
              value={text(definition.protocol)}
              options={Object.entries(providerProtocols).map(
                ([value, label]) => ({ value, label }),
              )}
              onChange={(value) => update("protocol", value)}
            />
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
          {!editing && (
            <Field label="Save in">
              <ProviderSelect
                label="Save in"
                icon="folder"
                value={text(scope.scope, "user")}
                options={[
                  { value: "user", label: "User settings" },
                  { value: "workspace", label: "Workspace settings" },
                ]}
                onChange={(scope) =>
                  onChange({
                    ...value,
                    write_scope:
                      scope === "user"
                        ? { scope: "user" }
                        : {
                            scope: "workspace",
                            workspace_id: workspaces.rows[0]?.id || "",
                          },
                  })
                }
              />
            </Field>
          )}
          <Field label="Activation">
            <ProviderSelect
              label="Activation"
              icon="check"
              value={String(value.enabled === true)}
              options={[
                { value: "true", label: "Enabled" },
                { value: "false", label: "Disabled" },
              ]}
              onChange={(enabled) =>
                onChange({ ...value, enabled: enabled === "true" })
              }
            />
          </Field>
          {editing && scopeMigration && (
            <Field label="Scope">
              <ProviderSelect
                label="Scope"
                icon={scope.workspace_id ? "folder" : "person"}
                value={text(scope.workspace_id) || "user"}
                disabled={
                  scopeMigration.disabled ||
                  !workspaces.loaded ||
                  !!workspaces.error
                }
                searchLabel="Search workspaces"
                options={[
                  {
                    value: "user",
                    label: "User",
                    group: "User settings",
                    icon: "person",
                  },
                  ...workspaces.rows
                    .filter(
                      (row) =>
                        !row.deleted_at &&
                        (!row.archived || row.id === scope.workspace_id),
                    )
                    .map((row) => ({
                      value: text(row.id),
                      label: nameOf(row),
                      group: "Workspaces",
                      icon: "folder" as const,
                      literal: true,
                      disabled: !!row.archived,
                    })),
                ]}
                onChange={(value) => {
                  if (value === (text(scope.workspace_id) || "user")) return;
                  scopeMigration.onSelect(
                    value === "user"
                      ? { scope: "user" }
                      : { scope: "workspace", workspace_id: value },
                  );
                }}
                footer={
                  <LoadMore operation="listWorkspaces" data={workspaces.data} />
                }
              />
            </Field>
          )}
        </div>
        {editing && scopeMigration?.hint && (
          <p className="muted small">{scopeMigration.hint}</p>
        )}
        {editing && scopeMigration && workspaces.error && (
          <p className="error-panel" role="alert">
            {workspaces.error.message}
          </p>
        )}
        {!editing && scope.scope === "workspace" && (
          <>
            <Field label="Workspace">
              <ProviderSelect
                label="Workspace"
                icon="folder"
                value={text(scope.workspace_id)}
                options={[
                  { value: "", label: "Choose a workspace" },
                  ...workspaces.rows.map((row) => ({
                    value: text(row.id),
                    label: nameOf(row),
                    literal: true,
                  })),
                ]}
                onChange={(workspace_id) =>
                  onChange({
                    ...value,
                    write_scope: { scope: "workspace", workspace_id },
                  })
                }
              />
            </Field>
            <LoadMore operation="listWorkspaces" data={workspaces.data} />
          </>
        )}
        <details className="provider-create-advanced">
          <summary>Models and advanced settings</summary>
          <p className="muted small">
            {editing
              ? "Existing models and capabilities are preserved unless you change them."
              : "Add models now or configure them after creating the provider."}
          </p>
          {(serviceConnection?.mode === "external" || !!definition.sdk_runtime_ref) && (
            <Field label="SDK runtime reference">
              <input
                readOnly={serviceConnection?.mode !== "external"}
                value={text(definition.sdk_runtime_ref)}
                spellCheck={false}
                onChange={(event) => update("sdk_runtime_ref", event.target.value || null)}
              />
            </Field>
          )}
          <ModelProviderContext.Provider value={candidate => modelDefaults(definition, candidate)}>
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
          </ModelProviderContext.Provider>
        </details>
      </div>
    </Localized>
  );
}
