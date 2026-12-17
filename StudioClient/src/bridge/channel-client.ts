import {
  ServiceError,
  type BridgeEvent,
  type ConnectionMode,
  type ServiceRequest,
  type ServiceResponse,
} from "./protocol";
import type { OperationId, Operations } from "../contracts/operation-types";
import type { DesktopBridge, TerminalEvent } from "../../desktop/shared/bridge";
import type { RuntimeRequest } from "../../desktop/service/provider-runtime";

export const desktopBridge = (): DesktopBridge | undefined =>
  typeof window === "undefined" ? undefined : window.zeekDesktop;
export const desktopAvailable = () => !!desktopBridge();
export function desktopWindow() {
  return desktopBridge()?.window ?? null;
}
function requireDesktop() {
  const bridge = desktopBridge();
  if (!bridge)
    throw new ServiceError({
      code: "desktop_required",
      message: "Open ZeekAgent Studio to connect to the background service.",
      retryable: false,
    });
  return bridge;
}
export interface RequestOptions {
  path?: Record<string, string>;
  query?: Record<string, unknown>;
  headers?: Record<string, string>;
  body?: unknown;
  requestId?: string;
  signal?: AbortSignal;
}
type SuccessEvent = Exclude<TerminalEvent, { type: "error" }>;
export function nativeRequest(
  command: string,
  args: Record<string, unknown>,
  options: {
    requestId?: string;
    signal?: AbortSignal;
    onProgress?: (bytes: number, total: number | null) => void;
    onUpgrade?: (active: boolean) => void;
  } = {},
): Promise<SuccessEvent> {
  let bridge: DesktopBridge;
  try {
    bridge = requireDesktop();
  } catch (error) {
    return Promise.reject(error);
  }
  const id = options.requestId || crypto.randomUUID();
  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (event: TerminalEvent | Error) => {
      if (done) return;
      done = true;
      options.signal?.removeEventListener("abort", abort);
      if (event instanceof Error) reject(event);
      else if (event.request_id !== id)
        reject(
          new ServiceError({
            code: "ipc_identity",
            message: "Desktop response identity did not match the request.",
            retryable: false,
          }),
        );
      else if (event.type === "error") reject(new ServiceError(event.error));
      else resolve(event);
    };
    const cancelled = () =>
      new ServiceError({
        code: "client_cancelled",
        message: "Client request cancelled. Service execution is unchanged.",
        retryable: false,
      });
    const abort = () => {
      void bridge.cancel(id).catch(() => {});
      finish(cancelled());
    };
    if (options.signal?.aborted) {
      finish(cancelled());
      return;
    }
    options.signal?.addEventListener("abort", abort, { once: true });
    const progress = (
      event: Extract<BridgeEvent, { type: "transfer_progress" }>,
    ) => {
      if (!done && event.request_id === id)
        options.onProgress?.(event.bytes, event.total ?? null);
    };
    let result: Promise<TerminalEvent>;
    switch (command) {
      case "service_request":
        result = bridge.serviceRequest(args.request as ServiceRequest);
        break;
      case "connection":
        result = bridge.configure(
          id,
          args.endpoint as string | null,
          args.mode as ConnectionMode | null,
          options.onUpgrade,
        );
        break;
      case "provider_runtime":
        result = bridge.providerRuntime(id, args.request as RuntimeRequest);
        break;
      case "choose_directory":
        result = bridge.chooseDirectory(id);
        break;
      case "upload_file":
        result = bridge.uploadFile(
          id,
          args.purpose as string,
          args.sessionId as string | null,
          progress,
        );
        break;
      case "download_file":
        result = bridge.downloadFile(
          id,
          args.artifactId as string,
          args.filename as string,
          progress,
        );
        break;
      case "verification_markdown":
        result = bridge.saveVerificationMarkdown(id, args.markdown as string, args.revision as number);
        break;
      case "open_external":
        result = bridge.openExternal(id, args.url as string);
        break;
      case "list_system_fonts":
        result = bridge.listSystemFonts(id);
        break;
      default:
        finish(
          new ServiceError({
            code: "unknown_desktop_operation",
            message: "Unsupported desktop operation.",
            retryable: false,
          }),
        );
        return;
    }
    void result.then(finish).catch((error) =>
      finish(
        new ServiceError({
          code: "ipc_error",
          message: String(error),
          retryable: false,
        }),
      ),
    );
  });
}
export async function request<K extends OperationId>(
  operation: K,
  options: RequestOptions = {},
): Promise<ServiceResponse<Operations[K]["response"]>> {
  const id = options.requestId || crypto.randomUUID();
  const input: ServiceRequest = {
    request_id: id,
    operation,
    path: options.path || {},
    query: options.query || {},
    headers: options.headers || {},
    body: options.body,
  };
  const event = await nativeRequest(
    "service_request",
    { request: input },
    { requestId: id, signal: options.signal },
  );
  if (event.type !== "response")
    throw new Error("Unexpected native response type.");
  return event.response as ServiceResponse<Operations[K]["response"]>;
}
export async function configureConnection(
  endpoint?: string,
  mode?: ConnectionMode,
  onUpgrade?: (active: boolean) => void,
) {
  const event = await nativeRequest("connection", {
    endpoint: endpoint ?? null,
    mode: mode ?? null,
  }, { onUpgrade });
  if (event.type !== "connection")
    throw new Error("Unexpected connection response.");
  return event;
}
export function subscribe(
  scope: {
    workspace_id?: string;
    session_id?: string;
    run_id?: string;
    after?: string;
    exclude_deltas?: boolean;
  },
  onEvent: (event: BridgeEvent) => void,
) {
  const bridge = requireDesktop();
  let closed = false;
  const stop = bridge.subscribe(
    { subscription_id: crypto.randomUUID(), ...scope },
    (event) => {
      if (!closed) onEvent(event);
    },
  );
  return () => {
    closed = true;
    stop();
  };
}
export async function chooseDirectory() {
  const event = await nativeRequest("choose_directory", {});
  return event.type === "selection" ? event.path : null;
}
export async function uploadFile(
  purpose: "message" | "import" | "evidence",
  sessionId?: string,
  onProgress?: (bytes: number, total: number | null) => void,
) {
  const event = await nativeRequest(
    "upload_file",
    { purpose, sessionId: sessionId ?? null },
    { onProgress },
  );
  if (event.type !== "response") throw new Error("Unexpected upload response.");
  return event.response;
}
export function downloadFile(
  artifactId: string,
  filename: string,
  onProgress?: (bytes: number, total: number | null) => void,
) {
  return nativeRequest(
    "download_file",
    { artifactId, filename },
    { onProgress },
  );
}
export function openExternal(url: string) {
  return nativeRequest("open_external", { url });
}
export function saveVerificationMarkdown(markdown: string, revision: number) {
  return nativeRequest("verification_markdown", { markdown, revision });
}
