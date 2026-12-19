import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { useClient } from "../../state/client-context";
import { Button } from "../../../../../packages/design-system/ui";

export interface TaskRelation {
  development_action: "auto" | "new" | "continue";
  development_id?: string;
}
export function TaskRelationControl({
  sessionId,
  disabled,
  value,
  onChange,
}: {
  sessionId: string;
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
  const selected = tasks.rows.find((task) => task.id === value.development_id);
  return (
    <div className="task-relation-control">
      <p className="task-relation-prompt" role="status">
        {t(
          "I couldn't tell which task you meant. Continue an earlier task or start a new one?",
        )}
      </p>
      <MenuSelect
        label="Task relationship"
        icon="branch"
        value={
          value.development_action === "continue"
            ? `continue:${value.development_id}`
            : value.development_action === "new"
              ? "new"
              : ""
        }
        disabled={disabled}
        hint="Choose a task relationship, then send again."
        options={[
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
        ]}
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
