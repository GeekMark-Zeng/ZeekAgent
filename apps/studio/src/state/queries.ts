import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";
import type { CoreApi } from "../../../../packages/client-core/api";
import type { OperationId } from "../../../../packages/client-sdk/generated/operation-types";
import type { RequestOptions } from "../../../../packages/desktop-bridge/channel-client";
import { useClient } from "./client-context";
import { record, items } from "../../../../packages/client-core/records";
export function useQuerySnapshot(api: CoreApi, key: string) {
  const subscribe = useCallback(
    (listener: () => void) => api.subscribeQuery(key, listener),
    [api, key],
  );
  return useSyncExternalStore(subscribe, () => api.snapshot(key));
}

export function useQuery(
  operation: OperationId,
  options: RequestOptions = {},
  enabled = true,
) {
  const { api, connected } = useClient();
  const key = api.key(operation, options);
  const state = useQuerySnapshot(api, key);
  const row = useMemo(() => record(state.data), [state.data]);
  const rows = useMemo(() => items(state.data), [state.data]);
  useEffect(() => {
    if (!connected || !enabled) return;
    const unwatch = api.watch(operation, options);
    void api.read(operation, options).catch(() => {});
    return unwatch;
  }, [api, key, connected, enabled]);
  return {
    ...state,
    reload: () => api.read(operation, options, true),
    row,
    rows,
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
