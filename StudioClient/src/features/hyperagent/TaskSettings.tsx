import { bindTabIndicator } from "../../tab-indicator";
import { useTranslation } from "../../i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { permissionOptions } from "../shared/permission-options";
import { harnessLabel, simHint, standardHint, simUnavailable, type HarnessMode } from "../shared/harness-mode";

export type TaskPermission = "workspace_readonly" | "workspace_full" | "full";
export const defaultTaskPermission: TaskPermission = "workspace_full";

export function taskPermission(value: unknown): TaskPermission | undefined {
  return value === "workspace_readonly" || value === "workspace_full" || value === "full" ? value : undefined;
}

export function TaskSettings({ permission, goal, mode, sim, disabled, onPermission, onGoal, onMode }: {
  permission?: TaskPermission;
  mode?: HarnessMode;
  sim: boolean;
  onMode(value?: HarnessMode): void;
  goal: boolean;
  disabled: boolean;
  onPermission(value: TaskPermission | undefined): void;
  onGoal(value: boolean): void;
}) {
  const t = useTranslation();
  const configured = permission !== defaultTaskPermission || goal || !!mode;
  return <MenuSelect
    label="Task settings"
    triggerLabel={goal ? "Task settings · Goal" : "Task settings"}
    icon="shield"
    className={`permission-picker hyper-task-settings${configured ? " is-configured" : ""}`}
    value={permission ?? ""}
    disabled={disabled}
    options={[...permissionOptions("full", t), {
      value: "",
      label: t("Use per-task grants"),
      icon: "book" as const,
      description: t("Read-only unless your instruction grants access to a named task."),
    }].map(option => ({ ...option, group: t("Workspace task permissions") }))}
    onChange={value => onPermission(taskPermission(value))}
    panelWidth={340}
    closeOnSelect={false}
    renderInWindow
    hint="Applies to an independent new task."
    footer={<div className="hyper-task-preferences">
      <div className="hyper-task-mode" role="group" aria-label={t("Workspace task mode")}>
        <span>{t("Workspace task mode")}</span>
        <div className="hyper-harness-options" ref={bindTabIndicator}>
          <button type="button" aria-pressed={!mode} onClick={() => onMode()} disabled={disabled}>
            {t("Use workspace defaults")}
          </button>
          {(["standard", "sim"] as const).map(option => (
            <button type="button" key={option} aria-pressed={option === mode}
              disabled={disabled || (option === "sim" && !sim)}
              data-tooltip={t(option === "standard" ? standardHint : sim ? simHint : simUnavailable)}
              onClick={() => onMode(option)}>{t(harnessLabel(option))}</button>
          ))}
        </div>
      </div>
      <button
      type="button"
      className="hyper-task-goal-switch"
      role="switch"
      aria-checked={goal}
      disabled={disabled}
      onClick={() => onGoal(!goal)}
    >
      <span>{t("Goal mode")}</span>
      <span className={`toggle${goal ? " on" : ""}`} aria-hidden="true"><span /></span>
    </button></div>}
  />;
}
