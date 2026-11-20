import { useEffect, useSyncExternalStore } from "react";
import type { OperationId } from "../contracts/operation-types";
import type { RequestOptions } from "../bridge/channel-client";
import { useClient } from "./client-context";
import { record, items } from "./records";
export function useQuery(
  operation: OperationId,
  options: RequestOptions = {},
  enabled = true,
) {
  const { api, connected } = useClient();
  const key = api.key(operation, options);
  const state = useSyncExternalStore(api.subscribe, () => api.snapshot(key));
  useEffect(() => {
    if (!connected || !enabled) return;
    const unwatch = api.watch(operation, options);
    void api.read(operation, options).catch(() => {});
    return unwatch;
  }, [api, key, connected, enabled]);
  return {
    ...state,
    reload: () => api.read(operation, options, true),
    row: record(state.data),
    rows: items(state.data),
  };
}
export function useCurrentSession(enabled = true) {
  const { selectedSessionId } = useClient();
  return useQuery(
    "getSession",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId && enabled,
  );
}
