import { useEffect, useMemo, useRef, useState } from "react";
import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { items, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { snapshotExpired } from "../../../../../packages/client-core/resource-errors";
import { serviceScope } from "../../../../../packages/client-core/service-scope";

type TranscriptOperation = "listHyperConversationTurns" | "listHyperObjectiveInputs" | "listHyperNotifications"
  | "listHyperNotificationSources" | "listHyperConversationInputs" | "listHyperTasks" | "listHyperTaskInstructions";

function mergeRows(latest: RecordValue[], older: RecordValue[]) {
  const rows = new Map(latest.map(row => [row.id, row]));
  for (const row of older) if (!rows.has(row.id)) rows.set(row.id, row);
  return [...rows.values()];
}

interface History {
  scope: string;
  filterHead?: unknown;
  rows: RecordValue[];
  next: string;
  cursors: string[];
}

export function useTranscriptHistory(
  operation: TranscriptOperation, options: RequestOptions, enabled: boolean, epoch: string,
) {
  const client = useClient();
  const { api, connected } = client;
  const queryKey = api.key(operation, options);
  const key = JSON.stringify([serviceScope(client), epoch, api.connectionGeneration, queryKey]);
  const head = useQuery(operation, options, enabled);
  // Pending work can leave the result set. Never merge a new filtered head with stale pages.
  const filtered = operation === "listHyperTasks" && options.query?.needs_input === true;
  const filterHead = filtered ? head.data : undefined;
  const [history, setHistory] = useState<History>();
  const [load, setLoad] = useState({ scope: "", pending: false, error: "" });
  const active = useRef<AbortController | null>(null);

  useEffect(() => () => api.evict(operation, options), [api, key]);
  useEffect(() => () => {
    active.current?.abort();
    active.current = null;
  }, [api, key, connected, enabled]);
  useEffect(() => {
    if (!enabled || !head.loaded || head.error) return;
    if (filtered) {
      setHistory(current => current?.filterHead === filterHead ? current : undefined);
      return;
    }
    setHistory(current => current?.scope === key
      ? { ...current, rows: mergeRows(items(head.data), current.rows) } : current);
  }, [key, enabled, filtered, filterHead, head.loaded, head.error, head.data]);

  const older = history?.scope === key && history.filterHead === filterHead ? history : undefined;
  const next = enabled ? (older?.next ?? text(head.row.next_cursor)) : "";
  const rows = useMemo(() => enabled ? mergeRows(items(head.data), older?.rows ?? []) : [],
    [enabled, older?.rows, head.data]);

  async function loadOlder() {
    if (!next || !connected || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setLoad({ scope: key, pending: true, error: "" });
    const olderOptions = {
      ...options,
      query: { ...options.query, cursor: next },
      signal: controller.signal,
    };
    try {
      const received = record(await api.read(operation, olderOptions, true));
      if (controller.signal.aborted) return;
      const cursors = [...(older?.cursors ?? []), next];
      const following = text(received.next_cursor);
      if (following && cursors.includes(following)) throw Error("CoreService repeated a pagination cursor.");
      const headRows = items(api.snapshot(queryKey).data);
      setHistory({ scope: key, filterHead, rows: mergeRows(headRows, mergeRows(rows, items(received))),
        next: following, cursors });
      setLoad({ scope: key, pending: false, error: "" });
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (snapshotExpired(cause)) {
        try {
          const fresh = record(await head.reload());
          if (!controller.signal.aborted) {
            setHistory(filtered ? undefined : { scope: key, rows, next: text(fresh.next_cursor), cursors: [] });
          }
        } catch { /* Keep the visible history and allow another attempt. */ }
      }
      if (!controller.signal.aborted) setLoad({ scope: key, pending: false,
        error: cause instanceof Error ? cause.message : String(cause) });
    } finally {
      api.evict(operation, olderOptions);
      if (active.current === controller) active.current = null;
    }
  }

  return { ...head, rows, hasOlder: !!next, loadOlder,
    loadingOlder: !!active.current && connected && load.scope === key && load.pending,
    olderError: load.scope === key ? load.error : "" };
}
