import operations from "../../../packages/client-sdk/generated/operations.json";
import { desktopProtocolVersion, type IpcCall } from "../../../contracts/ipc/bridge";
import { failure } from "../transport/errors";
import { validateIdentity } from "../transport/contract";
import { validateMenuRequest } from "./menu-validation";
import { validateBrowserTabRequest } from "../../../contracts/ipc/tab-contract";
const methods: Record<string, readonly string[]> = {
  handshake: [],
  service: ["request"],
  connection: ["endpoint", "mode"],
  sdk: ["request"],
  directory: [],
  upload: ["purpose", "sessionId"],
  download: ["artifactId", "filename"],
  verificationMarkdown: ["markdown", "revision"],
  external: ["url"],
  diagnostic: ["source", "category", "stack"],
  window: ["action"],
  menu: ["request"],
  browser: ["action", "request"],
  browsing: ["request"],
};
// Never record renderer-supplied arguments, IDs, URLs or unrecognized operation names.
export function diagnosticOperation(call: IpcCall | undefined) {
  if (call?.method !== "service") return undefined;
  const request = call.args.request as Record<string, unknown> | undefined;
  return operations.find(({ id }) => id === request?.operation)?.id;
}

export function validateCall(value: unknown): IpcCall {
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw failure("invalid_ipc", "Invalid desktop request.");
  const call = value as IpcCall;
  if (call.version !== desktopProtocolVersion)
    throw failure(
      "desktop_version_mismatch",
      "Desktop resources do not match. Rebuild or reinstall Studio.",
    );
  validateIdentity(call.id);
  if (
    typeof call.method !== "string" ||
    !Object.hasOwn(methods, call.method) ||
    !call.args ||
    typeof call.args !== "object" ||
    Array.isArray(call.args) ||
    Object.keys(value).some(
      (key) => !["version", "id", "method", "args"].includes(key),
    ) ||
    Object.keys(call.args).some((key) => !methods[call.method].includes(key))
  )
    throw failure("invalid_ipc", "Unsupported desktop operation or arguments.");
  if (Buffer.byteLength(JSON.stringify(call)) > 32 * 1024 * 1024)
    throw failure("ipc_too_large", "Desktop request exceeds its size limit.");
  const string = (key: string, max: number, nullable = false) => {
    const input = call.args[key];
    if (nullable && (input === null || input === undefined)) return;
    if (typeof input !== "string" || input.length > max || input.includes("\0"))
      throw failure("invalid_ipc", `Invalid ${key}.`);
  };
  const matches = (value: unknown, options: readonly string[]) =>
    typeof value === "string" && options.includes(value);
  if (call.method === "service") {
    const request = call.args.request as Record<string, unknown>;
    if (
      !request ||
      typeof request !== "object" ||
      request.request_id !== call.id ||
      Object.keys(request).some(
        (key) =>
          ![
            "request_id",
            "operation",
            "path",
            "query",
            "headers",
            "body",
          ].includes(key),
      )
    )
      throw failure(
        "invalid_ipc",
        "The request identity or structure is invalid.",
      );
  }
  if (call.method === "connection") {
    string("endpoint", 2048, true);
    if (
      call.args.mode != null &&
      !matches(call.args.mode, ["managed", "external"])
    )
      throw failure("invalid_ipc", "Invalid connection mode.");
  }
  if (call.method === "upload") {
    string("sessionId", 512, true);
    string("purpose", 16);
  }
  if (call.method === "download") {
    string("artifactId", 512);
    string("filename", 512);
  }
  if (call.method === "external") string("url", 8192);
  if (call.method === "verificationMarkdown") {
    if (typeof call.args.markdown !== "string" || !call.args.markdown.startsWith("# ") ||
        !Number.isSafeInteger(call.args.revision) || Number(call.args.revision) < 0)
      throw failure("invalid_ipc", "Invalid verification report.");
  }
  if (call.method === "menu") validateMenuRequest(call.args.request);
  if (call.method === "browsing") validateBrowserTabRequest(call.args.request);
  if (
    call.method === "browser" &&
    !matches(call.args.action, ["state", "display", "inspect", "finish"])
  )
    throw failure("invalid_ipc", "Invalid browser preview operation.");
  if (
    call.method === "window" &&
    !matches(call.args.action, ["minimize", "toggleMaximize", "close", "isMaximized"])
  )
    throw failure("invalid_ipc", "Invalid window action.");
  if (call.method === "diagnostic") {
    string("category", 64);
    string("stack", 8192);
    if (!matches(call.args.source, ["window", "promise", "react"]))
      throw failure("invalid_ipc", "Invalid diagnostic source.");
  }
  return call;
}

export function trustedAppUrl(value: string, development = false) {
  try {
    const url = new URL(value);
    if (url.username || url.password) return false;
    return (
      (url.protocol === "studio:" && url.hostname === "app" && !url.port) ||
      (development && url.origin === "http://localhost:1420")
    );
  } catch {
    return false;
  }
}

export function externalUrl(value: string) {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw failure("invalid_url", "Invalid external URL.");
  }
  if (
    !["http:", "https:"].includes(url.protocol) ||
    !url.hostname ||
    url.username ||
    url.password
  )
    throw failure(
      "invalid_url",
      "Only HTTP(S) authorization links can be opened.",
    );
  return url.href;
}
