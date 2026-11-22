export const permissionLabels: Record<string, string> = {
  workspace_readonly: "Workspace read-only",
  workspace_full: "Workspace access",
  full: "Full access",
};

export function permissionOptions(ceiling: unknown, translate: (label: string) => string) {
  const levels = Object.entries(permissionLabels);
  const last = levels.findIndex(([value]) => value === ceiling);
  return levels.slice(0, last + 1).map(([value, label]) => ({ value, label: translate(label) }));
}
