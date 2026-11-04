import type { useClient } from "../../state/client-context";

export function workspacePreferenceScope({
  endpoint,
  serviceConnection,
}: Pick<ReturnType<typeof useClient>, "endpoint" | "serviceConnection">) {
  return serviceConnection?.mode === "managed" && serviceConnection.data_dir
    ? `managed:${serviceConnection.data_dir}`
    : endpoint;
}
