import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Button } from "../../ui";
import { agentModeOptions } from "../shared/agent-modes";
import { LoadMore } from "../shared/LoadMore";
import { MenuSelect } from "../shared/MenuSelect";
import "./default-agent-mode.css";

export function DefaultAgentMode({
  value,
  disabled,
  onChange,
}: {
  value: RecordValue;
  disabled: boolean;
  onChange: (value: RecordValue) => void;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const agents = useQuery("listAgents");
  const mode = text(value.default_agent) || "deepbuild";
  return (
    <Localized>
      <h3>Agent defaults</h3>
      <div className="setting-row default-agent-setting">
        <div>
          <strong>Default agent mode</strong>
          <p>
            Used for new conversations without a workspace override. Existing
            conversations keep their selected mode.
          </p>
        </div>
        <MenuSelect
          label="Default agent mode"
          value={mode}
          options={agentModeOptions(agents.rows, mode, t)}
          onChange={(next) => onChange({ ...value, default_agent: next })}
          icon="brain"
          disabled={disabled}
          className="default-agent-picker"
          panelWidth={300}
          align="end"
          footer={
            agents.error ? (
              <div className="settings-query-error">
                <span>{agents.error.message}</span>
                <Button
                  icon="refresh"
                  onClick={() =>
                    void agents.reload().catch((error) => notice(error.message))
                  }
                >
                  Retry
                </Button>
              </div>
            ) : agents.row.next_cursor ? (
              <LoadMore operation="listAgents" options={{}} data={agents.data} />
            ) : undefined
          }
        />
      </div>
    </Localized>
  );
}
