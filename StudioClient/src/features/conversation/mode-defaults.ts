import type { CoreApi } from "../../state/api";
import { useQuery } from "../../state/queries";
import { record, text, versionHeaders } from "../../state/records";

export function useModeDefault(workspaceId: string, enabled = true) {
  const service = useQuery("getServiceSettings", {}, enabled);
  const workspace = useQuery(
    "getWorkspaceConfiguration",
    { path: { workspace_id: workspaceId } },
    enabled && !!workspaceId,
  );
  const selected = workspaceId ? workspace : service;
  return {
    mode: text(
      workspaceId
        ? record(workspace.row.effective).default_agent
        : service.row.default_agent,
    ),
    loaded: selected.loaded,
    error: selected.error,
  };
}

export async function rememberFirstMode(api: CoreApi, mode: string) {
  const current = record(await api.read("getServiceSettings", {}, true));
  if (text(current.default_agent)) return;
  const response = await api.mutate("patchServiceSettings", {
    headers: versionHeaders(current),
    body: { default_agent: mode },
  });
  api.set("getServiceSettings", {}, response.data);
  api.refresh("getWorkspaceConfiguration");
}
