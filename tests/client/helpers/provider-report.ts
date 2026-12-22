import catalog from "../../../packages/client-sdk/generated/provider-support.json";
import type { ProviderRuntimeInfo } from "../../../packages/desktop-bridge/provider-runtime-client";

export function adapterReport(id: keyof typeof catalog, available = true): ProviderRuntimeInfo {
  return {
    format: "zeek.provider-runtime/1",
    adapter: "native",
    version: "0.1.0",
    integration_id: id,
    catalog_revision: catalog[id].catalogRevision,
    protocols: catalog[id].protocols.map((protocol) => ({
      protocol,
      available,
      restriction: available ? null : "host_unavailable",
    })),
    restricted_identities: ["azure_cli"],
  };
}
