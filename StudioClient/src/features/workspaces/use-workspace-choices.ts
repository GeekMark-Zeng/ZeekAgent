import { useQuery } from "../../state/queries";
import { text } from "../../state/records";

export function useWorkspaceChoices(id: string) {
  const workspaces = useQuery("listWorkspaces");
  const selected = useQuery(
    "getWorkspace",
    { path: { workspace_id: id } },
    !!id,
  );
  const rows = [...workspaces.rows];
  if (id && !rows.some((row) => row.id === id))
    rows.push(selected.row.id === id ? selected.row : { id, name: id });
  return {
    ...workspaces,
    rows,
    selected: rows.find((row) => text(row.id) === id),
  };
}
