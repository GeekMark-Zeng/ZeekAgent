import { useEffect, useRef, useState, type ReactNode } from "react";
import type { RequestOptions } from "../../../../../packages/desktop-bridge/channel-client";
import { items, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";

type Collection =
  | "listSessions"
  | "listWorkspaces"
  | "listMessages"
  | "listSessionRuns"
  | "listHyperConversations"
  | "listHyperConversationTurns"
  | "listHyperObjectives"
  | "listHyperConversationInputs"
  | "listHyperNotifications"
  | "listHyperObjectiveInputs"
  | "listHyperTasks"
  | "listHyperRequirements"
  | "listHyperTaskReports";

interface Continuation {
  key: string;
  head: unknown;
  rows: RecordValue[];
  cursors: string[];
  next: string;
}

export function useRecordedList(operation: Collection, options: RequestOptions = {}) {
  const { api, connected } = useClient();
  const key = api.key(operation, options);
  const first = useQuery(operation, options);
  const [continuation, setContinuation] = useState<Continuation>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const tail = continuation?.key === key && continuation.head === first.data ? continuation : undefined;
  const next = tail?.next ?? text(first.row.next_cursor);
  const snapshot = text(first.row.snapshot_cursor);

  useEffect(() => {
    setPending(false);
    setError("");
    return () => {
      request.current?.abort();
      request.current = null;
      api.evict(operation, options);
    };
  }, [api, key]);

  async function extend() {
    if (!next || !connected || request.current) return;
    const handle = new AbortController();
    request.current = handle;
    setPending(true);
    setError("");
    const page = {
      ...options,
      signal: handle.signal,
      query: { ...options.query, cursor: next, ...(snapshot && { snapshot_cursor: snapshot }) },
    };
    try {
      const value = record(await api.read(operation, page));
      if (handle.signal.aborted || api.snapshot(key).data !== first.data) return;
      const cursors = [...(tail?.cursors ?? []), next];
      const cursor = text(value.next_cursor);
      const rows = [...(tail?.rows ?? first.rows)];
      const received = items(value);
      const ids = new Set(rows.map((row) => row.id));
      if (
        !Array.isArray(value.items) ||
        (cursor && !received.length) ||
        cursors.includes(cursor) ||
        (snapshot && snapshot !== value.snapshot_cursor)
      )
        throw new Error("The history snapshot changed. Reconnect to continue.");
      for (const item of received) {
        if (!text(item.id) || ids.has(item.id))
          throw new Error("The history snapshot changed. Reconnect to continue.");
        ids.add(item.id);
        rows.push(item);
      }
      setContinuation({ key, head: first.data, cursors, next: cursor, rows });
    } catch (reason) {
      if (!handle.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      if (request.current === handle) {
        request.current = null;
        setPending(false);
      }
      api.evict(operation, page);
    }
  }

  return {
    rows: tail?.rows ?? first.rows,
    busy: !first.loaded || first.loading || pending,
    error: first.error?.message || error,
    retry: first.error ? () => void first.reload().catch(() => {}) : extend,
    next: connected ? next : "",
    extend,
  };
}

export function RecordedList<Row>({
  source,
  children,
  empty = "No records in this snapshot.",
}: {
  source: Omit<ReturnType<typeof useRecordedList>, "rows"> & { rows: Row[] };
  children: (row: Row) => ReactNode;
  empty?: string;
}) {
  const t = useTranslation();
  const end = useRef<HTMLDivElement>(null);
  const { rows, busy, error, retry, next, extend } = source;
  const observe = typeof IntersectionObserver !== "undefined";
  useEffect(() => {
    const target = end.current;
    if (!observe || !target || !next || error || busy) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) void extend();
      },
      { rootMargin: "0px 0px 96px" },
    );
    observer.observe(target);
    return () => observer.disconnect();
  }, [next, error, busy, observe, extend]);
  return (
    <>
      {rows.map(children)}
      {error ? (
        <div role="alert" className="history-note">
          <span data-no-i18n>{t(error)}</span>
          <Button onClick={retry}>{t("Retry")}</Button>
        </div>
      ) : busy ? (
        <p role="status" className="history-note">
          {t("Loading…")}
        </p>
      ) : next ? (
        observe ? (
          <div ref={end} className="history-end" aria-hidden />
        ) : (
          <Button onClick={() => void extend()}>{t("Load more")}</Button>
        )
      ) : rows.length === 0 ? (
        <p className="history-note">{t(empty)}</p>
      ) : null}
    </>
  );
}
