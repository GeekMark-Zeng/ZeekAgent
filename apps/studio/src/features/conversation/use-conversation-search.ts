import { useEffect, useMemo, useRef, useState } from "react";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";
import {
  items,
  nameOf,
  record,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { resourceUnavailable } from "../../../../../packages/client-core/resource-errors";

type SearchPage = {
  query: string;
  hits: RecordValue[];
  cursor: string;
  snapshot: string;
  loading: boolean;
  error?: Error;
};
const emptyPage: SearchPage = {
  query: "",
  hits: [],
  cursor: "",
  snapshot: "",
  loading: false,
};
const normalize = (value: string) =>
  value.normalize("NFKC").toLocaleLowerCase();

export function useConversationSearch(input: string) {
  const { api, endpoint, connected } = useClient();
  const query = input.trim();
  const [index, setIndex] = useState<RecordValue[]>([]);
  const indexRef = useRef(index);
  const [indexLoading, setIndexLoading] = useState(false);
  const [indexError, setIndexError] = useState<Error>();
  const [indexRevision, retryIndex] = useState(0);
  const [searchRevision, retrySearch] = useState(0);
  const [page, setPage] = useState(emptyPage);
  const more = useRef<() => Promise<void>>(async () => {});

  useEffect(() => {
    const controller = new AbortController();
    indexRef.current = [];
    setIndex([]);
    setIndexError(undefined);
    setIndexLoading(connected);
    if (connected)
      void api
        .list("listSessions", {
          query: { deleted: false, limit: 200 },
          signal: controller.signal,
        })
        .then((rows) => {
          if (controller.signal.aborted) return;
          const fetched = rows.filter(
            (row) => !row.deleted_at && !row.purged_at,
          );
          const fetchedIds = new Set(fetched.map((row) => text(row.id)));
          indexRef.current = [
            ...fetched,
            ...indexRef.current.filter((row) => !fetchedIds.has(text(row.id))),
          ];
          setIndex(indexRef.current);
        })
        .catch((error: Error) => {
          if (!controller.signal.aborted) setIndexError(error);
        })
        .finally(() => {
          if (!controller.signal.aborted) setIndexLoading(false);
        });
    return () => controller.abort();
  }, [api, endpoint, connected, indexRevision]);

  useEffect(() => {
    const controller = new AbortController();
    const seen = new Set<string>();
    let current: SearchPage = {
      ...emptyPage,
      query,
      loading: !!query && connected,
    };
    setPage(current);
    more.current = async () => {};
    const load = async (cursor = "") => {
      if (controller.signal.aborted) return;
      current = { ...current, loading: true, error: undefined };
      setPage(current);
      try {
        const response = await request("searchMessages", {
          query: {
            query,
            limit: 50,
            ...(cursor ? { cursor, snapshot_cursor: current.snapshot } : {}),
          },
          signal: controller.signal,
        });
        const data = record(response.data);
        const next = text(data.next_cursor);
        const snapshot = text(data.snapshot_cursor);
        if ((cursor && next === cursor) || (next && seen.has(next)))
          throw new Error(
            "CoreService repeated a search cursor. Refresh the search to continue.",
          );
        if (cursor && current.snapshot !== snapshot)
          throw new Error(
            "The search snapshot changed. Refresh the search to continue.",
          );
        const hits = items(data).filter((hit) =>
          ["user", "assistant"].includes(text(record(hit.message).role)),
        );
        const known = new Set(indexRef.current.map((row) => text(row.id)));
        const missing = [
          ...new Set(hits.map((hit) => text(record(hit.message).session_id))),
        ].filter((id) => id && !known.has(id));
        const resolved = await Promise.all(
          missing.map(async (id) => {
            try {
              return record(
                (
                  await request("getSession", {
                    path: { session_id: id },
                    signal: controller.signal,
                  })
                ).data,
              );
            } catch (error) {
              if (resourceUnavailable(error)) return null;
              throw error;
            }
          }),
        );
        if (controller.signal.aborted) return;
        for (const session of resolved) {
          if (
            session?.id &&
            !session.deleted_at &&
            !session.purged_at &&
            !indexRef.current.some((row) => row.id === session.id)
          )
            indexRef.current = [...indexRef.current, session];
        }
        setIndex(indexRef.current);
        if (cursor) seen.add(cursor);
        current = {
          query,
          hits: [...current.hits, ...hits],
          cursor: next,
          snapshot,
          loading: false,
        };
      } catch (error) {
        if (controller.signal.aborted) return;
        current = {
          ...current,
          loading: false,
          error: error instanceof Error ? error : new Error(String(error)),
        };
      }
      setPage(current);
      more.current = () =>
        current.loading || !current.cursor
          ? Promise.resolve()
          : load(current.cursor);
    };
    const timer =
      query && connected
        ? window.setTimeout(() => void load(), 200)
        : undefined;
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [api, endpoint, connected, query, searchRevision]);

  const results = useMemo(() => {
    const sessions = new Map(index.map((row) => [text(row.id), row]));
    const found = new Map<string, { session: RecordValue; snippet: string }>();
    const words = normalize(query).split(/\s+/).filter(Boolean);
    const ordered = [...index].sort((a, b) =>
      text(b.updated_at).localeCompare(text(a.updated_at)),
    );
    for (const session of ordered) {
      if (
        !query ||
        words.every((word) => normalize(nameOf(session)).includes(word))
      )
        found.set(text(session.id), { session, snippet: "" });
    }
    if (page.query === query)
      for (const hit of page.hits) {
        const id = text(record(hit.message).session_id);
        const session = sessions.get(id);
        if (session && !found.get(id)?.snippet)
          found.set(id, { session, snippet: text(hit.snippet) });
      }
    const rows = [...found.values()];
    return query ? rows : rows.slice(0, 20);
  }, [index, page, query]);
  return {
    results,
    loading:
      indexLoading ||
      (!!query && connected && (page.query !== query || page.loading)),
    error: indexError ?? (page.query === query ? page.error : undefined),
    hasMore: page.query === query && !!page.cursor,
    loadMore: () => more.current(),
    retry: () => {
      if (indexError) retryIndex((n) => n + 1);
      else retrySearch((n) => n + 1);
    },
  };
}
