import { useTranslation } from "../../i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { permissionOptions } from "../shared/permission-options";

export type TaskPermission = "workspace_readonly" | "workspace_full" | "full";

export function taskPermission(value: unknown): TaskPermission | undefined {
  return value === "workspace_readonly" || value === "workspace_full" || value === "full" ? value : undefined;
}

export function TaskSettings({ permission, goal, disabled, onPermission, onGoal }: {
  permission?: TaskPermission;
  goal: boolean;
  disabled: boolean;
  onPermission(value: TaskPermission | undefined): void;
  onGoal(value: boolean): void;
}) {
  const t = useTranslation();
  return <MenuSelect
    label="Task settings"
    triggerLabel={goal ? "Task settings · Goal" : "Task settings"}
    icon="shield"
    className={`permission-picker hyper-task-settings${permission || goal ? " is-configured" : ""}`}
    value={permission ?? ""}
    disabled={disabled}
    options={[{
      value: "",
      label: t("Workspace read-only by default"),
      icon: "book" as const,
      description: t("A named task can use an access level explicitly granted in your instruction."),
    }, ...permissionOptions("full", t)].map(option => ({ ...option, group: t("Workspace task permissions") }))}
    onChange={value => onPermission(taskPermission(value))}
    panelWidth={320}
    closeOnSelect={false}
    renderInWindow
    hint="Applies to an independent new task."
    footer={<button
      type="button"
      className="hyper-task-goal-switch"
      role="switch"
      aria-checked={goal}
      disabled={disabled}
      onClick={() => onGoal(!goal)}
    >
      <span>{t("Goal mode")}</span>
      <span className={`toggle${goal ? " on" : ""}`} aria-hidden="true"><span /></span>
    </button>}
  />;
}
