import { spawn } from "node:child_process";
import { join } from "node:path";
import { stat } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import catalog from "../../src/contracts/provider-support.json";
import { failure } from "../transport/errors";
import type { ServicePaths } from "./paths";

export interface RuntimeRequest {
  integration_id: string;
  action: "inspect" | "install" | "upgrade";
  proxy_env?: string | null;
}
const support: Record<string, { sdkPlatforms: string[] }> = catalog;
export function validateRuntimeRequest(request: RuntimeRequest) {
  if (
    !request ||
    Object.keys(request).some(
      (key) => !["integration_id", "action", "proxy_env"].includes(key),
    ) ||
    !["inspect", "install", "upgrade"].includes(request.action)
  )
    throw failure("invalid_sdk_request", "Choose a declared SDK action.");
  if (!support[request.integration_id]?.sdkPlatforms.length)
    throw failure(
      "sdk_not_supported",
      "This integration has no bundled SDK installer.",
    );
  if (
    request.proxy_env != null &&
    (typeof request.proxy_env !== "string" ||
      !/^[a-z_][a-z0-9_]{0,99}$/i.test(request.proxy_env))
  )
    throw failure(
      "invalid_proxy_variable",
      "Choose an environment variable name, not a proxy URL.",
    );
  if (
    process.platform !== "win32" ||
    process.arch !== "x64" ||
    !support[request.integration_id].sdkPlatforms.includes("win32-amd64")
  )
    throw failure(
      "sdk_platform_unavailable",
      "Bundled SDK installation currently supports Windows x64. Install a matching platform lock with CoreService CLI.",
    );
}
export function validateRuntimeResult(data: unknown, request: RuntimeRequest) {
  const result = data as Record<string, unknown>;
  if (
    !result ||
    result.integration_id !== request.integration_id ||
    (result.sdk_runtime_ref !== null &&
      (typeof result.sdk_runtime_ref !== "string" ||
        !/^sdk_[a-f0-9]{64}$/.test(result.sdk_runtime_ref))) ||
    (result.installed && !result.sdk_runtime_ref) ||
    typeof result.installed !== "boolean" ||
    (request.action !== "inspect" && !result.installed)
  )
    throw failure(
      "sdk_installer_identity",
      "SDK installer returned an unexpected environment identity.",
    );
  return result;
}

export async function providerRuntime(
  paths: ServicePaths,
  request: RuntimeRequest,
  signal: AbortSignal,
) {
  validateRuntimeRequest(request);
  const cancellation = () =>
    failure(
      "sdk_install_cancelled",
      "SDK setup cancelled. No provider was created by the installer.",
    );
  if (signal.aborted) throw cancellation();
  const supervisor = join(paths.runtime, "studio_supervisor.py");
  const installed = await stat(supervisor).catch(() => null);
  if (signal.aborted) throw cancellation();
  if (!installed?.isFile())
    throw failure(
      "sdk_installer_missing",
      "Update the bundled CoreService runtime before installing provider dependencies.",
    );
  return await new Promise<Record<string, unknown>>((resolve, reject) => {
    const args = [
      "-I",
      "-u",
      supervisor,
      "sdk",
      "--data-dir",
      paths.dataDir,
      "--nonce",
      randomUUID(),
      "--action",
      request.action,
      "--integration",
      request.integration_id,
    ];
    if (request.proxy_env) args.push("--proxy-env", request.proxy_env);
    const child = spawn(join(paths.runtime, "python.exe"), args, {
      cwd: paths.dataDir,
      windowsHide: true,
      stdio: ["pipe", "pipe", "ignore"],
    });
    let bytes = Buffer.alloc(0);
    let problem: unknown;
    const stop = (error: unknown) => {
      problem ??= error;
      if (child.pid !== undefined && !child.killed) child.kill();
    };
    const abort = () => stop(cancellation());
    const timer = setTimeout(
      () =>
        stop(
          failure(
            "sdk_install_timeout",
            "SDK setup timed out. Retry to resume installation of the same locked environment.",
          ),
        ),
      request.action !== "inspect" ? 960000 : 30000,
    );
    const clear = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", abort);
      child.stdin.destroy();
    };
    signal.addEventListener("abort", abort, { once: true });
    child.stdin.on("error", () => {});
    child.stdout.on("data", (chunk) => {
      if (problem) return;
      if (bytes.length + chunk.length > 32768)
        stop(
          failure(
            "sdk_installer_output",
            "SDK installer exceeded its output limit.",
          ),
        );
      else bytes = Buffer.concat([bytes, chunk]);
    });
    child.once("error", () => {
      clear();
      reject(problem ?? failure("sdk_install_failed", "Unable to start SDK setup."));
    });
    child.once("close", (code) => {
      clear();
      if (problem) {
        reject(problem);
        return;
      }
      if (code !== 0) {
        reject(
          failure(
            "sdk_install_failed",
            "SDK setup failed. Check SDK compatibility, platform wheels, network, and the selected proxy environment variable, then retry.",
          ),
        );
        return;
      }
      try {
        resolve(
          validateRuntimeResult(JSON.parse(bytes.toString("utf8")), request),
        );
      } catch (error) {
        reject(error);
      }
    });
    if (signal.aborted) abort();
  });
}
