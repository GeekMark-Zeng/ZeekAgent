import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";

export function useWorkspaceChoices(id: string, enabled = true) {
  const workspaces = useQuery("listWorkspaces", {}, enabled);
  const selected = useQuery(
    "getWorkspace",
    { path: { workspace_id: id } },
    !!id && enabled,
  );
  const rows = [...workspaces.rows];
  if (id && !rows.some((row) => row.id === id))
    rows.push(selected.row.id === id ? selected.row : { id, name: id });
  return {
    ...workspaces,
    rows,
    selected: rows.find((row) => text(row.id) === id),
    selectedError: selected.error,
  };
}
