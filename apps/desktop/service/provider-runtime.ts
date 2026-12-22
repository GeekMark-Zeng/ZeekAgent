import { execFile } from "node:child_process";
import type { RuntimeRequest } from "../../../contracts/ipc/bridge";
import catalog from "../../../packages/client-sdk/generated/provider-support.json";
import { bundledRuntime, requireBundledFile } from "../runtime/bundled";
import { failure } from "../transport/errors";
import type { ServicePaths } from "./paths";

const support: Record<string, { protocols: string[]; catalogRevision: string }> = catalog;

function fields(value: unknown, names: string[]): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === names.length && names.every((key) => Object.hasOwn(value, key));
}

// Keep the existing IPC channel, but never let an older renderer initiate
// installation, dependency upgrades, proxy selection or profile access.
export function validateRuntimeRequest(request: RuntimeRequest) {
  if (!fields(request, ["integration_id", "action"]) ||
      request.action !== "inspect" ||
      typeof request.integration_id !== "string" ||
      !Object.hasOwn(support, request.integration_id))
    throw failure("invalid_provider_runtime_request", "Select a declared local adapter to inspect.");
}

function validRoute(entry: unknown, protocol: string) {
  return fields(entry, ["protocol", "available", "restriction"]) && entry.protocol === protocol &&
    ((entry.available === true && entry.restriction === null) ||
     (entry.available === false && typeof entry.restriction === "string" &&
       /^[a-z_]{1,64}$/.test(entry.restriction)));
}

export function validateRuntimeResult(data: unknown, request: RuntimeRequest) {
  validateRuntimeRequest(request);
  const source = support[request.integration_id];
  if (
    !fields(data, ["format", "adapter", "integration_id", "version", "catalog_revision",
      "protocols", "restricted_identities"]) ||
    data.format !== "zeek.provider-runtime/1" || data.adapter !== "native" ||
    data.integration_id !== request.integration_id ||
    data.catalog_revision !== source.catalogRevision ||
    typeof data.version !== "string" || !/^[a-z0-9][a-z0-9.+-]{0,63}$/i.test(data.version) ||
    !Array.isArray(data.protocols) || data.protocols.length !== source.protocols.length ||
    data.protocols.some((entry, index) => !validRoute(entry, source.protocols[index])) ||
    !Array.isArray(data.restricted_identities) ||
    !data.restricted_identities.every((id) => typeof id === "string" && /^[a-z_]{1,64}$/.test(id))
  )
    throw failure("provider_runtime_identity", "The local adapter identity did not match the selected integration.");
  return data;
}

export async function providerRuntime(paths: ServicePaths, request: RuntimeRequest, signal: AbortSignal) {
  validateRuntimeRequest(request);
  const cancelled = () => failure("provider_runtime_cancelled", "Local adapter check cancelled.");
  if (signal.aborted) throw cancelled();
  const { cli } = bundledRuntime(paths.runtime);
  await requireBundledFile(cli);
  if (signal.aborted) throw cancelled();
  return new Promise<Record<string, unknown>>((resolve, reject) => {
    const child = execFile(cli, ["provider-runtime", "--integration", request.integration_id], {
      cwd: paths.runtime,
      env: { SystemRoot: process.env.SystemRoot, WINDIR: process.env.WINDIR },
      windowsHide: true,
      encoding: "utf8",
      maxBuffer: 32768,
      timeout: 30000,
      signal,
    }, (error, output) => {
      if (signal.aborted) return reject(cancelled());
      if (error) return reject(failure("provider_runtime_failed", "The local adapter could not be inspected."));
      try {
        resolve(validateRuntimeResult(JSON.parse(output), request));
      } catch {
        reject(failure("provider_runtime_identity", "The local adapter identity did not match the selected integration."));
      }
    });
    child.stdin?.end();
  });
}
