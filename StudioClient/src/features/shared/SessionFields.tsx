import { useId } from "react";
import { useQuery } from "../../state/queries";
import {
  nameOf,
  record,
  records,
  text,
  type RecordValue,
} from "../../state/records";
import { Localized } from "../../i18n";
import { Field } from "../../ui";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { useWorkspaceChoices } from "../workspaces/use-workspace-choices";
import { SchemaFields } from "./SchemaFields";
import { LoadMore } from "./LoadMore";
import { agentModeOptions } from "./agent-modes";
import { ComposerModeControl } from "../conversation/ComposerModeControl";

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
  const options = workspaceId ? { query: { workspace_id: workspaceId } } : {};
  const agents = useQuery("listAgents", options);
  const providers = useQuery("listProviders", options);
  const id = useId();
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
          Choose a project folder, or start a conversation without a workspace.
        </p>
        <Field label="Agent mode">
          <ComposerModeControl
            session={value}
            run={{}}
            running={false}
            disabled={false}
            draft
            onBusy={onBusyChange}
            onChange={async (patch) => onChange({ ...value, ...patch })}
          />
        </Field>
        <div className="session-workspace-row">
          <Field label="Workspace">
            <select
              value={workspaceId}
              onChange={(event) =>
                change("workspace_id", event.target.value || null)
              }
            >
              <option value="">No workspace</option>
              {workspaces.rows.map((row) => (
                <option
                  data-no-i18n
                  key={text(row.id)}
                  value={text(row.id)}
                  disabled={
                    !!row.archived ||
                    !!row.deleted_at ||
                    (!!workspaces.availability[text(row.id)] &&
                      workspaces.availability[text(row.id)] !== "available")
                  }
                >
                  {nameOf(row)}
                </option>
              ))}
            </select>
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
          hint="The conversation starts immediately. Its title will update in the background."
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
        <Field label="Execution mode">
          <select
            value={text(value.execution_mode, "trusted_local")}
            onChange={(event) => change("execution_mode", event.target.value)}
          >
            <option value="trusted_local">Trusted local</option>
            <option value="isolated">Isolated</option>
          </select>
        </Field>
        <details className="session-advanced">
          <summary>Agent and model</summary>
          <div className="form-grid">
            <Field
              label="Agent"
              hint="Leave blank to use the workspace default agent."
            >
              <input
                list={`${id}-agents`}
                value={text(value.mode)}
                placeholder="Use workspace default"
                onChange={(event) => optional("mode", event.target.value)}
              />
              <datalist id={`${id}-agents`}>
                {agentModeOptions(
                  agents.rows,
                  text(value.mode),
                  (label) => label,
                )
                  .filter((option) => !option.disabled)
                  .map((option) => (
                    <option key={option.value} value={option.value} />
                  ))}
              </datalist>
            </Field>
            <Field label="Model" hint="Leave blank to use the default model.">
              <input
                list={`${id}-models`}
                value={text(value.model_ref)}
                placeholder="Use default model"
                onChange={(event) => optional("model_ref", event.target.value)}
              />
              <datalist id={`${id}-models`}>
                {providers.rows
                  .filter((row) => row.enabled !== false)
                  .flatMap((provider) =>
                    records(record(provider.definition).model_profiles).map(
                      (model) => (
                        <option
                          data-no-i18n
                          key={`${provider.id}/${model.name}`}
                          value={`${provider.id}/${model.name}`}
                        >
                          {nameOf(provider)}
                        </option>
                      ),
                    ),
                  )}
              </datalist>
            </Field>
          </div>
        </details>
      </div>
    </Localized>
  );
}
