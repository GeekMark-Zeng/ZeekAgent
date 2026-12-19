import { useCallback, useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import type { CheckpointTarget } from "./use-checkpoint-details";

export function savedId(row: RecordValue) {
  return text(record(row.checkpoint_ref).checkpoint_id);
}
export function checkpointPaths(row: RecordValue): string[] {
  return Array.isArray(row.changed_paths)
    ? row.changed_paths.filter(
        (path): path is string => typeof path === "string" && path.length > 0,
      )
    : [];
}
export function checkpointPathCount(row: RecordValue) {
  return typeof row.changed_path_count === "number"
    ? row.changed_path_count
    : checkpointPaths(row).length;
}
export function matchesCheckpoint(row: RecordValue, target: CheckpointTarget) {
  return (
    row.source_run_id === target.runId && savedId(row) === target.checkpointId
  );
}

export function useCheckpointCatalog(
  sessionId: string,
  enabled: boolean,
  loadThrough?:
    "all" | { runId: string; checkpointId?: string; withFiles?: boolean },
) {
  const { api, connected, endpoint } = useClient();
  const options = { path: { session_id: sessionId } };
  const list = useQuery("listCheckpoints", options, enabled && !!sessionId);
  const key = api.key("listCheckpoints", options);
  const more = text(list.row.next_cursor);
  const snapshot = text(list.row.snapshot_cursor);
  const pageKey = JSON.stringify([endpoint, key, snapshot, more]);
  const active = useRef(pageKey);
  active.current = pageKey;
  const pending = useRef("");
  const [state, setState] = useState<{ key: string; error?: string }>();
  const pageError = state?.key === pageKey ? state.error : undefined;
  const loadingMore = state?.key === pageKey && !state.error;

  const loadNext = useCallback(async () => {
    if (!enabled || !connected || !more || pending.current === pageKey) return;
    pending.current = pageKey;
    setState({ key: pageKey });
    const base = api.snapshot(key).data;
    const pageOptions = {
      path: { session_id: sessionId },
      query: { cursor: more, snapshot_cursor: snapshot },
    };
    try {
      const page = record(await api.read("listCheckpoints", pageOptions));
      if (active.current !== pageKey) return;
      if (api.snapshot(key).data !== base) {
        setState(undefined);
        return;
      }
      if (page.snapshot_cursor !== snapshot || page.next_cursor === more) {
        throw new Error("The checkpoint list changed. Reload the checkpoints.");
      }
      api.set(
        "listCheckpoints",
        { path: { session_id: sessionId } },
        {
          ...page,
          items: [...records(record(base).items), ...records(page.items)],
        },
      );
      setState(undefined);
    } catch (error) {
      if (active.current === pageKey)
        setState({
          key: pageKey,
          error: error instanceof Error ? error.message : String(error),
        });
    } finally {
      if (pending.current === pageKey) pending.current = "";
      api.evict("listCheckpoints", pageOptions);
    }
  }, [api, enabled, connected, key, sessionId, more, snapshot, pageKey]);
  const seek =
    loadThrough === "all" ||
    (!!loadThrough &&
      !list.rows.some(
        (row) =>
          row.source_run_id ===
            (loadThrough.runId || list.rows[0]?.source_run_id) &&
          (!loadThrough.withFiles || checkpointPathCount(row) > 0) &&
          (!loadThrough.checkpointId ||
            savedId(row) === loadThrough.checkpointId),
      ));
  useEffect(() => {
    if (seek && !list.loading && !list.error && !loadingMore && !pageError)
      void loadNext();
  }, [seek, list.loading, list.error, loadingMore, pageError, loadNext]);
  const retry = () => {
    setState(undefined);
    return list.reload();
  };
  return { ...list, more, loadNext, loadingMore, pageError, retry };
}
