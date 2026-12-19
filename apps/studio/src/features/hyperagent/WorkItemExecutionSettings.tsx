import { useEffect, useRef, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { SessionReasoningControl } from "../conversation/SessionReasoningControl";
import { configuredModels } from "../../../../../packages/client-core/providers/model-profiles";
import { MenuSelect } from "../shared/MenuSelect";
import { permissionOptions } from "../../../../../packages/client-core/shared/permission-options";

function catalogRef(providers: RecordValue[], reference: string) {
  const split = reference.indexOf("/");
  if (split < 1) return reference;
  const key = reference.slice(0, split);
  const provider =
    providers.find((row) => row.id === key) ??
    providers.find((row) => {
      const name = text(record(row.definition).name);
      return name === key || encodeURIComponent(name) === key;
    });
  return provider ? text(provider.id) + reference.slice(split) : reference;
}

export function visibleModelRef(reference: unknown) {
  return text(reference).replace(/^provider_[0-9a-f]{32}\//, "");
}

function Editor({
  task,
  epoch,
  enabled,
  close,
}: {
  task: RecordValue;
  epoch: string;
  enabled: boolean;
  close: () => void;
}) {
  const { api } = useClient();
  const t = useTranslation();
  const initial = record(task.requested_settings);
  const permissions = permissionOptions(task.permission_ceiling, t);
  const initialPermission = permissions.find(option => option.value === initial.permission_level)?.value
    ?? permissions.at(-1)?.value ?? "";
  const [providers, setProviders] = useState<RecordValue[]>([]);
  const [model, setModel] = useState(text(initial.model_ref));
  const [effort, setEffort] = useState(text(initial.reasoning_effort));
  const [permission, setPermission] = useState<string>(initialPermission);
  const [now, setNow] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const attempt = useRef<{ payload: string; key: string } | null>(null);
  const workspace = text(task.workspace_id);
  useEffect(() => {
    let current = true;
    void api
      .list("listProviders", { query: { workspace_id: workspace, limit: 100 } })
      .then(
        (rows) => {
          if (current) setProviders(rows);
        },
        (failure) => {
          if (current)
            setError(
              failure instanceof Error ? failure.message : String(failure),
            );
        },
      );
    return () => {
      current = false;
    };
  }, [api, workspace]);
  const options = configuredModels(providers);
  const chosen = catalogRef(providers, model);
  const activeModel = catalogRef(providers, text(task.current_model_ref));
  const selected = chosen || activeModel;
  const provider = providers.find((row) =>
    selected.startsWith(text(row.id) + "/"),
  );
  const definition = record(provider?.definition);
  const profile = records(definition.model_profiles).find(
    (row) => text(provider?.id) + "/" + text(row.name) === selected,
  );
  const changedModel =
      chosen !== catalogRef(providers, text(initial.model_ref)),
    changedEffort = effort !== text(initial.reasoning_effort);
  const changedPermission = permission !== initialPermission;
  const needsConfirmation = !task.run_id && task.dispatch_reason === "receiver_settings_unclear";
  const canRestart =
    enabled &&
    !!task.run_id &&
    task.intent === "active" &&
    task.objective_intent === "active" &&
    (changedModel ||
      changedEffort ||
      (!!chosen && chosen !== activeModel) ||
      (!!effort && effort !== text(task.current_reasoning_effort)) ||
      task.model_change_status === "held");
  const ceilingLabel = permissions.at(-1)?.label;
  async function save() {
    if (saving || !epoch) return;
    const body = {
      database_epoch: epoch,
      control_epoch: number(task.control_epoch),
      objective_control_epoch: number(task.objective_control_epoch),
      expected_run_id: text(task.run_id) || null,
      ...((needsConfirmation || changedModel || (now && canRestart)) && {
        model_ref: model || null,
      }),
      ...(changedEffort && { reasoning_effort: effort || null }),
      ...(changedPermission && { permission_level: permission }),
      ...(now && canRestart && { apply_mode: "stop_then_restart" }),
    };
    const signature = JSON.stringify(body);
    if (attempt.current?.payload !== signature)
      attempt.current = { payload: signature, key: crypto.randomUUID() };
    setSaving(true);
    setError("");
    try {
      await api.mutate("updateHyperTaskExecutionSettings", {
        path: { task_id: text(task.id) },
        headers: {
          "If-Match": `"${number(task.settings_revision)}"`,
          "Idempotency-Key": attempt.current.key,
        },
        body,
      });
      close();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      api.refresh("getHyperTask", { task_id: text(task.id) });
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="hyper-setting-editor">
      <MenuSelect
        label="Execution model"
        value={chosen}
        icon="cpu"
        disabled={saving}
        options={[
          { value: "", label: t("Inherit model selection") },
          ...options,
        ]}
        searchLabel="Search models"
        triggerLabel={
          options.find((option) => option.value === chosen)?.label ||
          model ||
          t("Inherit model selection")
        }
        onChange={(value) => {
          if (value !== chosen) {
            setModel(value);
            setEffort("");
          }
        }}
      />
      {(profile?.reasoning === true || !!effort) && (
        <SessionReasoningControl
          profile={profile}
          protocol={text(definition.protocol)}
          disabled={saving}
          effort={effort}
          onChange={(value) => setEffort(value || "")}
        />
      )}
      <MenuSelect
        label="Work-item permission"
        value={permission}
        icon="shield"
        disabled={saving || !ceilingLabel}
        options={permissions}
        onChange={setPermission}
      />
      {ceilingLabel && (
        <small>
          {t("Original permission grant")} · {ceilingLabel}
        </small>
      )}
      {canRestart && (
        <label className="hyper-setting-now">
          <input
            type="checkbox"
            checked={now}
            disabled={saving}
            onChange={(event) => setNow(event.target.checked)}
          />
          <span>{t("Stop the current Run and apply now")}</span>
        </label>
      )}
      <div className="hyper-setting-actions">
        <button
          className="text-button"
          type="button"
          disabled={
            saving ||
            !epoch ||
            !(
              needsConfirmation ||
              changedModel ||
              changedEffort ||
              changedPermission ||
              (now && canRestart)
            )
          }
          onClick={() => void save()}
        >
          {needsConfirmation ? t("Confirm work-item settings") : t("Save work-item settings")}
        </button>
        <button
          className="text-button"
          type="button"
          disabled={saving}
          onClick={close}
        >
          {t("Cancel")}
        </button>
      </div>
      {error && (
        <p role="alert" data-no-i18n>
          {error}
        </p>
      )}
    </div>
  );
}

export function WorkItemExecutionSettings({
  task,
  epoch,
  enabled = true,
}: {
  task: RecordValue;
  epoch: string;
  enabled?: boolean;
}) {
  const [editing, setEditing] = useState("");
  const t = useTranslation();
  const scope = JSON.stringify([
    epoch,
    task.id,
    task.run_id,
    task.settings_revision,
    task.control_epoch,
    task.objective_control_epoch,
    task.permission_ceiling,
  ]);
  const next = record(task.requested_settings);
  const objectiveStopped = task.objective_intent === "stopped";
  if (!number(task.settings_revision)) return null;
  return (
    <Localized>
      <section className="hyper-execution-settings">
        <dl>
          {(!objectiveStopped || !!task.current_model_ref) && <>
            <dt>{objectiveStopped ? "Execution model" : "Current Run model"}</dt>
            <dd data-no-i18n title={text(task.current_model_ref)}>
              {visibleModelRef(task.current_model_ref) || t("Awaiting first Run")}
              {task.current_reasoning_effort ? " · " + text(task.current_reasoning_effort) : ""}
            </dd>
          </>}
          {!objectiveStopped && <>
            <dt>Next Run model</dt>
            <dd data-no-i18n title={text(next.model_ref)}>
              {visibleModelRef(next.model_ref) || t("Inherit model selection")}
              {next.reasoning_effort ? " · " + text(next.reasoning_effort) : ""}
            </dd>
          </>}
          <dt>Settings source</dt>
          <dd>
            {task.settings_source === "work_item"
              ? "Work-item settings"
              : "Original instruction"}
          </dd>
        </dl>
        {!objectiveStopped && task.model_change_status === "pending" && (
          <p role="status">Waiting for the previous execution to settle</p>
        )}
        {!objectiveStopped && task.model_change_status === "held" && (
          <p role="status">Model change needs review</p>
        )}
        {task.management_state === "managed" &&
          task.intent !== "stopped" &&
          !objectiveStopped &&
          task.state !== "review_required" &&
          (editing === scope ? (
            <Editor
              key={scope}
              task={task}
              epoch={epoch}
              enabled={enabled}
              close={() => setEditing("")}
            />
          ) : (
            <button
              className="text-button"
              type="button"
              disabled={!epoch}
              onClick={() => setEditing(scope)}
            >
              <Glyph name="settings" size={13} /> Edit work-item settings
            </button>
          ))}
      </section>
    </Localized>
  );
}
