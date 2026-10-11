import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Localized, useTranslation } from "../../i18n";
import { MenuSelect } from "../shared/MenuSelect";
import { agentModeOptions } from "../shared/agent-modes";
import { rememberFirstMode, useModeDefault } from "./mode-defaults";
import { modeSwitchPending, switchRunMode } from "./RunModeSwitch";
import { LoadMore } from "../shared/LoadMore";
import { Button } from "../../ui";

export function ComposerModeControl({
  session,
  run,
  running,
  disabled,
  draft,
  onChange,
  onBusy,
}: {
  session: RecordValue;
  run: RecordValue;
  running: boolean;
  disabled: boolean;
  draft: boolean;
  onChange: (body: RecordValue) => Promise<void>;
  onBusy: (busy: boolean) => void;
}) {
  const { api, connected, notice, endpoint } = useClient();
  const t = useTranslation();
  const workspaceId = text(session.workspace_id);
  const agents = useQuery(
    "listAgents",
    workspaceId ? { query: { workspace_id: workspaceId } } : {},
  );
  const defaults = useModeDefault(workspaceId);
  const handoff = useQuery(
    "getRunModeSwitch",
    { path: { run_id: text(run.id) } },
    !!run.id,
  );
  const switching = modeSwitchPending(handoff.row.status);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current++;
    pending.current = false;
    setBusy(false);
    onBusy(false);
    return () => {
      epoch.current++;
    };
  }, [api, endpoint, session.id, run.id, onBusy]);
  const mode = running ? text(run.mode) : text(session.mode) || defaults.mode;
  const options = agentModeOptions(agents.rows, mode, t).filter(
    (option) =>
      !running || ["ultrabuild", "deepbuild", mode].includes(option.value),
  );
  if (!mode)
    options.unshift({ value: "", label: t("Choose mode"), disabled: true });
  const choose = async (value: string) => {
    if (pending.current || disabled || !connected || switching) return;
    const started = epoch.current;
    pending.current = true;
    setBusy(true);
    onBusy(true);
    try {
      if (running && run.id) await switchRunMode(api, run, value);
      else {
        if (draft && !defaults.mode) await rememberFirstMode(api, value);
        if (started === epoch.current) await onChange({ mode: value });
      }
    } catch (error) {
      if (started === epoch.current)
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (started === epoch.current) {
        pending.current = false;
        setBusy(false);
        onBusy(false);
      }
    }
  };
  return (
    <MenuSelect
      label="Agent mode"
      icon="code"
      className="agent-picker"
      align="start"
      value={mode}
      options={options}
      disabled={disabled || !connected || switching}
      busy={busy}
      hint={
        running
          ? "Switch this task safely. The default for new tasks stays unchanged."
          : draft && !defaults.mode
            ? "Choose a mode once. Your choice will be remembered."
            : "Mode for the next task"
      }
      onChange={(value) => void choose(value)}
      footer={
        <Localized>
          {!draft && (
            <div className="mode-default-control">
              <span>Default for new tasks</span>
              <select
                aria-label="Default for new tasks"
                value={text(session.mode)}
                disabled={disabled || busy || !connected}
                onKeyDown={(event) => event.stopPropagation()}
                onChange={(event) =>
                  void onChange({ mode: event.target.value })
                }
              >
                {!session.mode && (
                  <option value="" disabled>
                    {t("Choose mode")}
                  </option>
                )}
                {agentModeOptions(agents.rows, text(session.mode), t).map(
                  (option) => (
                    <option
                      key={option.value}
                      value={option.value}
                      disabled={option.disabled}
                    >
                      {option.label}
                    </option>
                  ),
                )}
              </select>
              <small>
                Changing this default does not switch the current task.
              </small>
            </div>
          )}
          {agents.error ? (
            <Button
              icon="refresh"
              onClick={() =>
                void agents.reload().catch((error) => notice(error.message))
              }
            >
              Retry
            </Button>
          ) : (
            <LoadMore
              operation="listAgents"
              options={
                workspaceId ? { query: { workspace_id: workspaceId } } : {}
              }
              data={agents.data}
            />
          )}
        </Localized>
      }
    />
  );
}
