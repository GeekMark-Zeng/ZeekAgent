import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { subscribe } from "../../../../packages/desktop-bridge/channel-client";
import { useClient } from "./client-context";
import { RunProjection } from "../../../../packages/client-core/runs/run-projection";
import { connectRunStream } from "../../../../packages/client-core/runs/run-stream";

export function useRunStream(runId: string) {
  const { api, connected, notice } = useClient();
  const projection = useMemo(() => new RunProjection(), [runId]);
  const view = useSyncExternalStore(projection.subscribe, projection.snapshot);
  const [streamState, setStreamState] = useState("idle");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!connected || !runId) return;
    return connectRunStream(api, runId, projection, subscribe, setStreamState, notice);
  }, [api, runId, projection, connected, retry]);
  return {
    ...view,
    streamState: runId && !connected ? "disconnected" : streamState,
    retry: () => setRetry((value) => value + 1),
  };
}
