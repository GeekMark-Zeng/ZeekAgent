import { nativeRequest } from "./channel-client";

export interface ProviderRuntimeInfo {
  format: "zeek.provider-runtime/1";
  adapter: "native";
  integration_id: string;
  catalog_revision: string;
  version: string;
  protocols: Array<{ protocol: string; available: boolean; restriction: string | null }>;
  restricted_identities: string[];
}

export async function providerRuntime(
  integrationId: string,
  signal?: AbortSignal,
): Promise<ProviderRuntimeInfo> {
  const event = await nativeRequest(
    "provider_runtime",
    { request: { integration_id: integrationId, action: "inspect" } },
    { signal },
  );
  if (event.type !== "response")
    throw new Error("Unexpected local adapter response.");
  return event.response.data as ProviderRuntimeInfo;
}
