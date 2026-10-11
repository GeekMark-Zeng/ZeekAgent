import { record, text, type RecordValue } from "../../state/records";
import type { MenuOption } from "./MenuSelect";
import { menuControlIcons } from "./menu-control-icons";

const scopeOrder: Record<string, number> = {
  builtin: 0,
  user_zeek: 1,
  workspace_zeek: 2,
};

export function agentModeOptions(
  agents: RecordValue[],
  selected: string,
  t: (value: string) => string,
): MenuOption[] {
  const main = agents.filter(
    (agent) => record(agent.definition).type === "main",
  );
  const byName = new Map<string, RecordValue>();
  for (const agent of main) {
    const name = text(record(agent.definition).name);
    const previous = byName.get(name);
    if (
      !previous ||
      (scopeOrder[text(record(agent.source).scope)] ?? 1) >=
        (scopeOrder[text(record(previous.source).scope)] ?? 1)
    )
      byName.set(name, agent);
  }
  const modes: MenuOption[] = [
    {
      value: "ultrabuild",
      label: "UltraBuild",
      icon: menuControlIcons.build,
      description: t(
        "Coordinate parallel development when it benefits the task",
      ),
    },
    {
      value: "deepbuild",
      label: "DeepBuild",
      icon: menuControlIcons.build,
      description: t(
        "Focused implementation with optional read-only specialists",
      ),
    },
    {
      value: "plan",
      label: t("Plan"),
      icon: menuControlIcons.plan,
      description: t("Explore and plan the work"),
    },
  ];
  for (const [name, agent] of byName) {
    const source = record(agent.source);
    const builtin = source.scope === "builtin";
    const option = modes.find((item) => item.value === name);
    if (option) {
      option.disabled = agent.enabled === false;
      if (!builtin) {
        option.label = name;
        option.description =
          text(record(agent.definition).description) || undefined;
      }
    } else if (!builtin || name !== "build") {
      if (agent.enabled !== false || selected === name)
        modes.push({
          value: name,
          label: name,
          description: text(record(agent.definition).description) || undefined,
          disabled: agent.enabled === false,
        });
    }
  }
  if (selected && !modes.some((option) => option.value === selected)) {
    const agent = main.find(
      (item) =>
        item.id === selected || record(item.source).qualified_name === selected,
    );
    const legacy =
      selected === "build" ||
      selected === "builtin:build" ||
      (record(agent?.source).scope === "builtin" &&
        record(agent?.definition).name === "build");
    const name = text(record(agent?.definition).name);
    const corresponding = modes.find((option) => option.value === name);
    modes.push(
      legacy
        ? {
            value: selected,
            label: t("Build (legacy)"),
            icon: menuControlIcons.build,
            description: t("Retains the existing Build strategy"),
            disabled: agent?.enabled === false,
          }
        : {
            value: selected,
            label: corresponding?.label || name || selected,
            description: agent
              ? text(record(agent.definition).description)
              : t("Current selection is unavailable"),
            disabled: !agent || agent.enabled === false,
            icon: corresponding?.icon,
          },
    );
  }
  return modes;
}

export function implementationMode(mode: unknown): string {
  const selected = text(mode);
  return selected && selected !== "plan" && selected !== "builtin:plan"
    ? selected
    : "builtin:ultrabuild";
}
