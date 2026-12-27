import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { permissionOptions } from "../../../../../packages/client-core/shared/permission-options";

export type TaskPermission = "workspace_readonly" | "workspace_full" | "full";
export const defaultTaskPermission: TaskPermission = "workspace_full";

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
  const configured = permission !== defaultTaskPermission || goal;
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
    hint="For new tasks only. Goal uses Standard mode."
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
