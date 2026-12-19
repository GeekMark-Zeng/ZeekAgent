import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { MenuSelect } from "../shared/MenuSelect";
import { menuControlIcons } from "../shared/menu-control-icons";

export function ConversationRuntimeControls({
  session,
  draft,
  disabled,
  running,
  busyAction,
  onBusyActionChange,
  onChange,
}: {
  session: RecordValue;
  draft: boolean;
  disabled: boolean;
  running: boolean;
  busyAction: string;
  onBusyActionChange: (value: string) => void;
  onChange: (body: RecordValue) => void;
}) {
  const t = useTranslation();
  return (
    <>
      <span
        className="execution-environment-control"
        data-tooltip={
          !draft
            ? t("The execution environment is fixed when a session is created.")
            : undefined
        }
      >
        <MenuSelect
          label="Execution environment"
          icon="terminal"
          className="execution-picker"
          value={text(session.execution_mode, "trusted_local")}
          disabled={disabled || !draft}
          options={[
            {
              value: "trusted_local",
              label: t("Trusted local"),
              icon: "terminal",
            },
            { value: "isolated", label: t("Isolated"), icon: "shield" },
          ]}
          onChange={(value) => onChange({ execution_mode: value })}
        />
      </span>
      {running && (
        <MenuSelect
          label="Message action while running"
          icon="right"
          className="running-action-picker"
          value={busyAction}
          disabled={disabled}
          options={[
            { value: "steer", label: t("Steer"), icon: menuControlIcons.steer },
            { value: "queue", label: t("Queue"), icon: menuControlIcons.queue },
          ]}
          onChange={onBusyActionChange}
        />
      )}
    </>
  );
}
