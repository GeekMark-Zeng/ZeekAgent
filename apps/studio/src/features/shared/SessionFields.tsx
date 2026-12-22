import { useQuery } from "../../state/queries";
import { catalogModelRef } from "../../../../../packages/client-core/providers/model-profiles";
import {
  nameOf,
  record,
  records,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { useWorkspaceChoices } from "../workspaces/use-workspace-choices";
import { useWorkspaceAvailability } from "../workspaces/use-workspace-availability";
import { SchemaFields } from "./SchemaFields";
import { LoadMore } from "./LoadMore";
import { SchemaSelect } from "./SchemaSelect";
import { MenuSelect } from "./MenuSelect";

export function SessionFields({
  value,
  onChange,
  onBusyChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  onBusyChange: (busy: boolean) => void;
}) {
  const workspaceId = text(value.workspace_id);
  const workspaces = useWorkspaceChoices(workspaceId);
  const { availability } = useWorkspaceAvailability(workspaces.rows);
  const options = workspaceId ? { query: { workspace_id: workspaceId } } : {};
  const providers = useQuery("listProviders", options);
  const change = (key: string, next: unknown) =>
    onChange({ ...value, [key]: next });
  const optional = (key: string, next: string) => {
    const updated = { ...value };
    if (next) updated[key] = next;
    else delete updated[key];
    onChange(updated);
  };
  return (
    <Localized>
      <div className="session-fields">
        <p className="muted session-intro">
          Choose a project folder, or start a session without a workspace.
        </p>
        <div className="session-workspace-row">
          <Field label="Workspace">
            <SchemaSelect
              label="Workspace"
              value={workspaceId}
              onChange={(value) => change("workspace_id", value || null)}
              options={[
                { value: "", label: "No workspace" },
                ...workspaces.rows.map((row) => ({
                  value: text(row.id),
                  label: nameOf(row),
                  disabled:
                    !!row.archived ||
                    !!row.deleted_at ||
                    (!!availability[text(row.id)] &&
                      availability[text(row.id)] !== "available"),
                })),
              ]}
            />
          </Field>
          <OpenWorkspaceButton
            onSelected={(row) => change("workspace_id", row.id)}
            onBusyChange={onBusyChange}
          />
        </div>
        {workspaceId && (
          <p className="workspace-path" data-no-i18n>
            {text(workspaces.selected?.root_path)}
          </p>
        )}
        {workspaces.error && (
          <p className="error-panel" role="alert">
            {workspaces.error.message}
          </p>
        )}
        <LoadMore operation="listWorkspaces" data={workspaces.data} />
        <Field
          label="First message"
          hint="The session starts immediately. Its title will update in the background."
        >
          <textarea
            aria-label="First message"
            value={text(
              records(record(value.input).content_blocks).find(
                (block) => block.type === "text",
              )?.text,
            )}
            onChange={(event) =>
              change("input", {
                ...record(value.input),
                content_blocks: [
                  { type: "text", text: event.target.value },
                  ...records(record(value.input).content_blocks).filter(
                    (block) => block.type !== "text",
                  ),
                ],
              })
            }
          />
        </Field>
        <details className="session-advanced">
          <summary>Structured first message</summary>
          <SchemaFields
            label="Input"
            schema={{ $ref: "#/components/schemas/UserInput" }}
            value={value.input || { content_blocks: [] }}
            onChange={(input) => change("input", input)}
          />
        </details>
        <Field label="Execution environment">
          <SchemaSelect
            label="Execution environment"
            value={text(value.execution_mode, "trusted_local")}
            onChange={(value) => change("execution_mode", value)}
            options={[
              { value: "trusted_local", label: "Trusted local" },
              { value: "isolated", label: "Isolated" },
            ]}
          />
        </Field>
        <details className="session-advanced">
          <summary>Model</summary>
          <div className="form-grid">
            <Field label="Model" hint="Leave blank to use the default model.">
              <div className="model-reference-input">
                <input
                  value={text(value.model_ref)}
                  placeholder="Use default model"
                  autoComplete="off"
                  onChange={(event) =>
                    optional("model_ref", event.target.value)
                  }
                />
                <MenuSelect
                  label="Configured models"
                  icon="caret"
                  className="dock-icon-menu model-reference-menu"
                  panelWidth={320}
                  searchLabel="Search models"
                  value={catalogModelRef(providers.rows, value.model_ref)}
                  onChange={(value) => optional("model_ref", value)}
                  options={providers.rows
                    .filter((row) => row.enabled !== false)
                    .flatMap((provider) =>
                      records(record(provider.definition).model_profiles).map(
                        (model) => ({
                          value: `${provider.id}/${model.name}`,
                          label: text(model.name),
                          description: nameOf(provider),
                        }),
                      ),
                    )}
                />
              </div>
            </Field>
          </div>
        </details>
      </div>
    </Localized>
  );
}
