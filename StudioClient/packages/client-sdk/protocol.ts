import type { OperationId } from "../../src/contracts/operation-types";

export interface ServiceRequest {
  request_id: string;
  operation: OperationId;
  path: Record<string, string>;
  query: Record<string, unknown>;
  headers: Record<string, string>;
  body?: unknown;
}
export type ConnectionMode = "managed" | "external";
export interface ConnectionInfo {
  endpoint: string;
  mode: ConnectionMode;
  data_dir: string | null;
  log_path: string | null;
  diagnostic_log_path?: string | null;
}
export interface ServiceResponse<T = unknown> {
  status: number;
  headers: Record<string, string>;
  data: T;
  body_base64?: string;
}
export interface ErrorDetail {
  code: string;
  message: string;
  retryable: boolean;
  status?: number | null;
  request_id?: string | null;
  details?: unknown;
}
export interface ServiceEvent {
  event_id: string;
  sequence: number;
  type: string;
  timestamp: string;
  session_id?: string | null;
  run_id?: string | null;
  turn_id?: string | null;
  attempt_id?: string | null;
  invocation_id?: string | null;
  generation?: number | null;
  payload: Record<string, unknown>;
}
export type BridgeEvent =
  | { type: "response"; request_id: string; response: ServiceResponse }
  | { type: "error"; request_id: string; error: ErrorDetail }
  | {
      type: "stream_state";
      subscription_id: string;
      state: string;
      error?: ErrorDetail | null;
    }
  | {
      type: "stream_event";
      subscription_id: string;
      cursor: string;
      event: ServiceEvent;
    }
  | {
      type: "transfer_progress";
      request_id: string;
      bytes: number;
      total?: number | null;
    }
  | { type: "file_saved"; request_id: string; path: string; bytes: number }
  | { type: "selection"; request_id: string; path: string | null }
  | ({ type: "connection"; request_id: string } & ConnectionInfo);
export class ServiceError extends Error {
  constructor(public readonly detail: ErrorDetail) {
    super(detail.message);
    this.name = "ServiceError";
  }
  get code() {
    return this.detail.code;
  }
}
