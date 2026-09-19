import { useQuery } from "../../state/queries";
import { text } from "../../state/records";
import { useWorkspaceAvailability } from "./use-workspace-availability";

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
  const availability = useWorkspaceAvailability(rows);
  return {
    ...availability,
    ...workspaces,
    rows,
    selected: rows.find((row) => text(row.id) === id),
    selectedError: selected.error,
  };
}
