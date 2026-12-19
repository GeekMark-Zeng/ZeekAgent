const choices = [
  {
    value: "workspace_readonly", label: "Workspace read-only", icon: "book",
    description: "Read workspace files without changing them",
  },
  {
    value: "workspace_full", label: "Workspace access", icon: "shield",
    description: "Edit files and run commands in the workspace. Outside or network access needs approval.",
  },
  {
    value: "full", label: "Full access", icon: "key",
    description: "Allow local file changes and native shell commands for this session",
  },
] as const;

export const permissionLabels: Record<string, string> = Object.fromEntries(
  choices.map(({ value, label }) => [value, label]),
);

export function permissionOptions(
  ceiling: unknown, translate: (label: string) => string, readOnlyLabel = "Workspace read-only",
) {
  const last = choices.findIndex(option => option.value === ceiling);
  return choices.slice(0, last + 1).map(({ value, label, icon, description }) => ({
    value,
    label: translate(value === "workspace_readonly" ? readOnlyLabel : label),
    icon,
    description: translate(description),
  }));
}
