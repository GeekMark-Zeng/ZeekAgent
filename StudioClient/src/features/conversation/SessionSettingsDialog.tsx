import { useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Localized, useTranslation } from "../../i18n";
import { Button, Field, IconButton } from "../../ui";
import { text, type RecordValue } from "../../state/records";
import type { MenuOption } from "../shared/MenuSelect";
import { useModalFocus } from "../shared/use-modal-focus";

export function SessionSettingsDialog({
  session,
  modes,
  mode,
  draft,
  disabled,
  workspaceName,
  running,
  busyAction,
  onBusyActionChange,
  onChange,
  onClose,
  agentFooter,
}: {
  session: RecordValue;
  modes: MenuOption[];
  mode: string;
  draft: boolean;
  disabled: boolean;
  workspaceName: string;
  running: boolean;
  busyAction: string;
  onBusyActionChange: (value: string) => void;
  onChange: (body: RecordValue) => void;
  onClose: () => void;
  agentFooter: ReactNode;
}) {
  const panel = useRef<HTMLElement>(null);
  const t = useTranslation();
  useModalFocus(panel, onClose);
  return createPortal(
    <Localized>
      <div
        className="modal-backdrop"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) onClose();
        }}
      >
        <section
          ref={panel}
          className="modal session-settings-dialog"
          role="dialog"
          aria-modal="true"
          aria-label="Session settings"
        >
          <header>
            <h2>Session settings</h2>
            <IconButton icon="close" label="Close dialog" onClick={onClose} />
          </header>
          <div className="modal-body">
            <Field label="Workspace">
              <p className="session-settings-workspace" data-no-i18n>
                {workspaceName ||
                  t(session.workspace_id ? "Workspace" : "No workspace")}
              </p>
            </Field>
            <Field label="Agent mode" hint="Applies to new turns">
              <select
                aria-label={t("Agent mode")}
                value={mode}
                disabled={disabled}
                onChange={(event) => onChange({ mode: event.target.value })}
              >
                {modes.map((option) => (
                  <option
                    key={option.value}
                    value={option.value}
                    disabled={option.disabled}
                    data-no-i18n
                  >
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            {agentFooter}
            <Field
              label="Execution mode"
              hint={
                draft
                  ? "Choose the execution environment before starting this conversation."
                  : "The execution environment is fixed when a conversation is created."
              }
            >
              <select
                aria-label={t("Execution mode")}
                value={text(session.execution_mode, "trusted_local")}
                disabled={disabled || !draft}
                onChange={(event) =>
                  onChange({ execution_mode: event.target.value })
                }
              >
                <option value="trusted_local">Trusted local</option>
                <option value="isolated">Isolated</option>
              </select>
            </Field>
            {running && (
              <Field label="Message action while running">
                <select
                  aria-label={t("Message action while running")}
                  value={busyAction}
                  disabled={disabled}
                  onChange={(event) => onBusyActionChange(event.target.value)}
                >
                  <option value="steer">Steer</option>
                  <option value="queue">Queue</option>
                </select>
                <p className="muted small">
                  Choose whether follow-up messages guide the active run or wait
                  for a new turn.
                </p>
              </Field>
            )}
          </div>
          <footer>
            <Button type="button" onClick={onClose}>
              Close
            </Button>
          </footer>
        </section>
      </div>
    </Localized>,
    document.body,
  );
}
