import { Channel, invoke, isTauri } from "@tauri-apps/api/core";
import {
  ServiceError,
  type BridgeEvent,
  type ServiceRequest,
  type ServiceResponse,
  type ConnectionMode,
} from "./protocol";
import type { Operations, OperationId } from "../contracts/operation-types";

const channels = new Map<string, Channel<BridgeEvent>>();
export const desktopAvailable = () => isTauri();
function requireDesktop() {
  if (!isTauri())
    throw new ServiceError({
      code: "desktop_required",
      message: "Open ZeekAgent Studio to connect to the background service.",
      retryable: false,
    });
}
export interface RequestOptions {
  path?: Record<string, string>;
  query?: Record<string, unknown>;
  headers?: Record<string, string>;
  body?: unknown;
  requestId?: string;
  signal?: AbortSignal;
}
type TerminalEvent = Extract<
  BridgeEvent,
  { type: "response" | "connection" | "selection" | "file_saved" }
>;
export function nativeRequest(
  command: string,
  args: Record<string, unknown>,
  options: {
    requestId?: string;
    signal?: AbortSignal;
    onProgress?: (bytes: number, total: number | null) => void;
  } = {},
): Promise<TerminalEvent> {
  try {
    requireDesktop();
  } catch (error) {
    return Promise.reject(error);
  }
  const requestId = options.requestId || crypto.randomUUID();
  return new Promise((resolve, reject) => {
    let done = false;
    const finish = (event: TerminalEvent | Error) => {
      if (done) return;
      done = true;
      channels.delete(requestId);
      options.signal?.removeEventListener("abort", abort);
      if (event instanceof Error) reject(event);
      else resolve(event);
    };
    const abort = () => {
      void invoke("cancel_request", { requestId }).catch(() => {});
      finish(
        new ServiceError({
          code: "client_cancelled",
          message: "Client request cancelled. Service execution is unchanged.",
          retryable: false,
        }),
      );
    };
    const channel = new Channel<BridgeEvent>();
    channel.onmessage = (event) => {
      if (!("request_id" in event) || event.request_id !== requestId || done)
        return;
      if (event.type === "error") finish(new ServiceError(event.error));
      else if (event.type === "transfer_progress")
        options.onProgress?.(event.bytes, event.total ?? null);
      else finish(event);
    };
    channels.set(requestId, channel);
    options.signal?.addEventListener("abort", abort, { once: true });
    if (options.signal?.aborted) {
      abort();
      return;
    }
    void invoke(command, { ...args, requestId, onEvent: channel }).catch(
      (error) =>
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
  const request: ServiceRequest = {
    request_id: id,
    operation,
    path: options.path || {},
    query: options.query || {},
    headers: options.headers || {},
    body: options.body,
  };
  const event = await nativeRequest(
    "service_request",
    { request },
    { requestId: id, signal: options.signal },
  );
  if (event.type !== "response")
    throw new Error("Unexpected native response type.");
  return event.response as ServiceResponse<Operations[K]["response"]>;
}
export async function configureConnection(
  endpoint?: string,
  mode?: ConnectionMode,
) {
  const event = await nativeRequest("connection", {
    endpoint: endpoint ?? null,
    mode: mode ?? null,
  });
  if (event.type !== "connection")
    throw new Error("Unexpected connection response.");
  return event;
}
export function subscribe(
  scope: {
    session_id?: string;
    run_id?: string;
    after?: string;
    exclude_deltas?: boolean;
  },
  onEvent: (event: BridgeEvent) => void,
) {
  requireDesktop();
  const id = crypto.randomUUID();
  const channel = new Channel<BridgeEvent>();
  let closed = false;
  channel.onmessage = (event) => {
    if (!closed) onEvent(event);
  };
  channels.set(id, channel);
  void invoke("subscribe_events", {
    subscription: { subscription_id: id, ...scope },
    onEvent: channel,
  }).catch((error) => {
    if (closed) return;
    onEvent({
      type: "stream_state",
      subscription_id: id,
      state: "failed",
      error: { code: "ipc_error", message: String(error), retryable: false },
    });
  });
  return () => {
    closed = true;
    channels.delete(id);
    void invoke("cancel_request", { requestId: id }).catch(() => {});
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
export async function downloadFile(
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
export async function openExternal(url: string) {
  return nativeRequest("open_external", { url });
}
