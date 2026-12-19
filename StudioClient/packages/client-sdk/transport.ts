import type { OperationId, Operations } from "../../src/contracts/operation-types";
import type { BridgeEvent, ServiceResponse } from "./protocol";

export interface RequestOptions {
  path?: Record<string, string>;
  query?: Record<string, unknown>;
  headers?: Record<string, string>;
  body?: unknown;
  requestId?: string;
  signal?: AbortSignal;
}

export type Request = <K extends OperationId>(
  operation: K, options?: RequestOptions,
) => Promise<ServiceResponse<Operations[K]["response"]>>;

export type Subscribe = (
  scope: { workspace_id?: string; session_id?: string; run_id?: string; after?: string; exclude_deltas?: boolean },
  onEvent: (event: BridgeEvent) => void,
) => () => void;
