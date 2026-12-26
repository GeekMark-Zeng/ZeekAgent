import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { permissionLabels } from "../../../../../packages/client-core/shared/permission-options";
import { visibleModelRef } from "../../../../../packages/client-core/providers/model-profiles";
import { WorkItemLink } from "./WorkItemLink";

export function WorkItemSettingsReceipt({ change, goal }: { change: RecordValue; goal: string }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const next = record(change.requested_settings);
  const model = text(next.model_ref);
  const effort = text(next.reasoning_effort);
  const permission = permissionLabels[text(next.permission_level)];
  const modelChanged = change.model_effect === "next_turn" || change.model_effect === "pending_restart";
  const permissionChanged = change.permission_effect === "next_tool" || change.permission_effect === "next_run";
  return (
    <div className="hyper-settings-receipt">
      <WorkItemLink goal={goal} task={text(change.task_id)}
        label={text(change.task_title) || t("Work-item settings")} open={open} onToggle={() => setOpen(!open)} />
      {(modelChanged || permissionChanged) ? (
        <dl>
          {modelChanged && <div>
            <dt>{t(change.model_effect === "pending_restart"
              ? "Model after the current execution settles" : "Next Run model")}</dt>
            <dd title={model} data-no-i18n>
              {visibleModelRef(model) || t("Inherit model selection")}
              {effort && <> · {effort}</>}
            </dd>
          </div>}
          {permissionChanged && <div>
            <dt>{t(change.permission_effect === "next_tool"
              ? "Permission from the next tool call" : "Permission for the next Run")}</dt>
            <dd>{t(permission)}</dd>
          </div>}
        </dl>
      ) : <small>{t("These settings were already in effect.")}</small>}
    </div>
  );
}
