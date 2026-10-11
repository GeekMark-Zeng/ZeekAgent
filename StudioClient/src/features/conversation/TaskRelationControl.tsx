import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { useClient } from "../../state/client-context";
import { Button } from "../../ui";

export interface TaskRelation {
  development_action: "auto" | "new" | "continue";
  development_id?: string;
}
export function TaskRelationControl({
  sessionId,
  run,
  steering,
  disabled,
  value,
  onChange,
}: {
  sessionId: string;
  run: RecordValue;
  steering: boolean;
  disabled: boolean;
  value: TaskRelation;
  onChange: (value: TaskRelation) => void;
}) {
  const t = useTranslation();
  const { openAction, notice } = useClient();
  const tasks = useQuery(
    "listSessionDevelopments",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  if (!sessionId) return null;
  const current = tasks.rows.find((task) => task.id === run.development_id);
  const selected = tasks.rows.find((task) => task.id === value.development_id);
  return (
    <div className="task-relation-control">
      <MenuSelect
        label="Task relationship"
        icon="branch"
        align="start"
        value={
          steering
            ? "current"
            : value.development_action === "continue"
              ? `continue:${value.development_id}`
              : value.development_action
        }
        disabled={disabled || steering}
        hint={
          steering
            ? "Guidance continues the current task and keeps its file ownership."
            : "Keep related fixes with their task, or start an independent goal."
        }
        options={
          steering
            ? [
                {
                  value: "current",
                  label: t("Continue current task"),
                  description: text(current?.goal) || undefined,
                },
              ]
            : [
                {
                  value: "auto",
                  label: t("Automatic task selection"),
                  description: t(
                    "Continue related work; start a new task for an independent goal",
                  ),
                },
                {
                  value: "new",
                  label: t("New independent task"),
                  description: t(
                    "Create a new goal without resetting unfinished work",
                  ),
                },
                ...tasks.rows.map((task) => ({
                  value: `continue:${task.id}`,
                  label: `${t("Continue task")}: ${text(task.goal, text(task.id))}`,
                  description: text(task.status),
                })),
              ]
        }
        onChange={(selected) =>
          onChange(
            selected.startsWith("continue:")
              ? {
                  development_action: "continue",
                  development_id: selected.slice(9),
                }
              : { development_action: selected === "new" ? "new" : "auto" },
          )
        }
        footer={
          !steering &&
          selected &&
          !["completed", "cancelled"].includes(text(selected.status)) ? (
            <Button
              icon="stop"
              disabled={disabled}
              onClick={() =>
                openAction({
                  operation: "abandonDevelopment",
                  initial: {},
                  options: {
                    path: { development_id: text(selected.id) },
                    headers: { "If-Match": `"${selected.revision}"` },
                  },
                  onSuccess: () => {
                    onChange({ development_action: "new" });
                    void tasks.reload().catch((error) => notice(error.message));
                  },
                })
              }
            >
              Abandon selected task
            </Button>
          ) : undefined
        }
      />
      {!!tasks.error && (
        <span role="status">
          {t("Task list unavailable. Retry before selecting an earlier task.")}
          <Button
            icon="refresh"
            disabled={disabled}
            onClick={() =>
              void tasks.reload().catch((error) => notice(error.message))
            }
          >
            Retry
          </Button>
        </span>
      )}
    </div>
  );
}
