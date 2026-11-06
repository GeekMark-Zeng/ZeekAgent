import { nativeRequest } from "./channel-client";

export interface ProviderRuntimeInfo {
  integration_id: string;
  sdk_runtime_ref: string | null;
  version?: string | null;
  installed: boolean;
  packages: number;
  system: string;
  machine: string;
  source_builds?: string[];
}

export async function providerRuntime(
  integrationId: string,
  action: "inspect" | "install" | "upgrade",
  proxyEnv?: string,
  signal?: AbortSignal,
): Promise<ProviderRuntimeInfo> {
  const event = await nativeRequest(
    "provider_runtime",
    {
      request: {
        integration_id: integrationId,
        action,
        proxy_env: proxyEnv || null,
      },
    },
    { signal },
  );
  if (event.type !== "response")
    throw new Error("Unexpected SDK runtime response.");
  return event.response.data as ProviderRuntimeInfo;
}
