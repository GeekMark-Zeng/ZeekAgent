import { text, type RecordValue } from "../../../packages/client-core/records";

/** For duplicate display names, show just enough of the registered path to tell the rows apart. */
export function workspacePathHints(workspaces: Iterable<RecordValue>): Map<string, string> {
  const groups = new Map<string, { id: string; parts: string[] }[]>();
  for (const row of workspaces) {
    const id = text(row.id);
    const root = text(row.root_path);
    const name = text(row.name).toLowerCase();
    if (!id || !name || row.deleted_at) continue;
    const parts = root.split(/[\\/]+/).filter(Boolean);
    if (parts.length > 1 && parts.at(-1)?.toLowerCase() === name) parts.pop();
    if (!parts.length && root) parts.push(root);
    const group = groups.get(name) ?? [];
    group.push({ id, parts });
    groups.set(name, group);
  }
  const hints = new Map<string, string>();
  for (const group of groups.values()) {
    if (group.length < 2) continue;
    const counts = new Map<string, number>();
    for (const { parts } of group) {
      for (let i = parts.length - 1; i >= 0; i--) {
        const suffix = parts.slice(i).join("/").toLowerCase();
        counts.set(suffix, (counts.get(suffix) ?? 0) + 1);
      }
    }
    for (const { id, parts } of group) {
      for (let i = parts.length - 1; i >= 0; i--) {
        const suffix = parts.slice(i).join("/");
        if (i === 0 || counts.get(suffix.toLowerCase()) === 1) {
          hints.set(id, suffix);
          break;
        }
      }
    }
  }
  return hints;
}
