import { useQuery } from "../../state/queries";
import { record, text } from "../../state/records";

export function useModeDefault(workspaceId: string, enabled = true) {
  const service = useQuery("getServiceSettings", {}, enabled);
  const workspace = useQuery(
    "getWorkspaceConfiguration",
    { path: { workspace_id: workspaceId } },
    enabled && !!workspaceId,
  );
  const selected = workspaceId ? workspace : service;
  return {
    mode:
      text(
        workspaceId
          ? record(workspace.row.effective).default_agent
          : service.row.default_agent,
      ) || "deepbuild",
    loaded: selected.loaded,
    error: selected.error,
  };
}
