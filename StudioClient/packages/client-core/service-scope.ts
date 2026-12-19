import type { CoreApi } from "./api";
import type { ConnectionInfo } from "../client-sdk/protocol";

type ServiceLocation = { endpoint: string; serviceConnection: ConnectionInfo | null };
type Connection = ServiceLocation & { api: CoreApi };

export function serviceScope({ endpoint, serviceConnection }: ServiceLocation) {
  return serviceConnection?.mode === "managed" && serviceConnection.data_dir
    ? `managed:${serviceConnection.data_dir}`
    : endpoint;
}

// Drafts survive a reconnect to their own service, but a pending write must not cross it.
export function captureConnection({
  api,
  endpoint,
  serviceConnection,
}: Connection) {
  const generation = api.connectionGeneration;
  return (current: Connection) =>
    current.api === api &&
    api.connectionGeneration === generation &&
    current.endpoint === endpoint &&
    current.serviceConnection === serviceConnection;
}
