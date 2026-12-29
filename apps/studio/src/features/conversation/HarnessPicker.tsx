import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { record } from "../../../../../packages/client-core/records";
import { MenuSelect, type MenuOption } from "../shared/MenuSelect";
import {
  harnessMode, simHint, standardHint, simUnavailable, type HarnessMode,
} from "../../../../../packages/client-core/shared/harness-mode";

const selections = new Map<string, HarnessMode>();

export function useHarnessSelection(key: string, workspace: string) {
  const user = useQuery("getServiceSettings", {});
  const project = useQuery("getWorkspaceConfiguration", { path: { workspace_id: workspace } }, !!workspace);
  const [, render] = useState(0);
  const available = user.row.available_harness_modes;
  const sim = !Array.isArray(available) || available.includes("sim");
  const selected = selections.get(key);
  const inherited = (workspace && harnessMode(record(project.row.effective).harness_mode))
    || harnessMode(user.row.harness_mode) || "standard";
  const choose = (mode?: HarnessMode) => {
    if (mode) selections.set(key, mode);
    else selections.delete(key);
    render(value => value + 1);
  };
  return {
    selected,
    inherited: sim ? inherited : "standard" as const,
    sim,
    choose,
    accept: (receipt: Record<string, unknown>, sent?: HarnessMode) => {
      if (receipt.harness_selection_applied === true && selections.get(key) === sent)
        choose();
    },
  };
}

export function HarnessPicker({ value, inherited, choose, enableGoal, sim, disabled }: {
  value?: HarnessMode;
  inherited: HarnessMode;
  choose(value?: HarnessMode): void;
  enableGoal?: () => void;
  sim: boolean;
  disabled: boolean;
}) {
  const t = useTranslation();
  const options: MenuOption[] = [
    { value: "standard", icon: "layout", label: t("Standard mode"), description: t(standardHint) },
  ];
  if (enableGoal) {
    options.push({
      value: "goal",
      icon: "goal",
      label: "Goal",
      description: t("Goal continues independent verification while progress is made."),
    });
  }
  options.push({
    value: "sim", icon: "feather", label: t("Sim"), description: t(sim ? simHint : simUnavailable), disabled: !sim,
  });
  return (
    <MenuSelect
      label="New task mode"
      value={value ?? inherited}
      onChange={next => next === "goal" ? enableGoal?.() : choose(harnessMode(next))}
      icon="layout"
      className={`harness-picker${value ? " is-configured" : ""}`}
      disabled={disabled}
      panelWidth={296}
      options={options}
      renderInWindow
      selectCurrent
      hint="For the next new task only. Goal uses Standard mode."
      footer={value && (
        <button type="button" className="harness-inherit" onClick={() => choose()}>
          {t("Use default mode")}
        </button>
      )}
    />
  );
}
