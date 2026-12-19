import { useEffect, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";

export function useTraceContexts(sessionId: string, enabled = true) {
  const { api, connected, endpoint } = useClient();
  const scope = `${endpoint}:${sessionId}`;
  const [history, setHistory] = useState<{
    scope: string;
    version: number;
    rows: RecordValue[];
  }>({ scope: "", version: 0, rows: [] });
  const version = enabled && history.scope === scope ? history.version : 0;
  const options = {
    path: { session_id: sessionId },
    query: { after_version: version },
  };
  const query = useQuery("listSessionContexts", options, false);
  useEffect(() => {
    if (!enabled) {
      setHistory({ scope: "", version: 0, rows: [] });
      return;
    }
    if (!sessionId || !connected) return;
    const unwatch = api.watch("listSessionContexts", options);
    void api.read("listSessionContexts", options, true).catch(() => {});
    return () => {
      unwatch();
      api.evict("listSessionContexts", options);
    };
  }, [api, connected, scope, version, enabled]);
  useEffect(() => {
    if (!enabled || !query.loaded || query.error || !query.rows.length) return;
    const next = number(query.row.next_version);
    if (next <= version) return;
    setHistory((previous) => {
      const merged = new Map(
        (previous.scope === scope ? previous.rows : []).map((row) => [
          text(row.id),
          row,
        ]),
      );
      for (const row of query.rows) {
        if (row.session_id !== sessionId) continue;
        const before = merged.get(text(row.id));
        if (!before || number(row.version) > number(before.version))
          merged.set(text(row.id), row);
      }
      return { scope, version: next, rows: [...merged.values()] };
    });
  }, [query.data, query.error, scope, version, enabled]);
  return {
    rows: enabled && history.scope === scope ? history.rows : [],
    error: query.error,
    loading: query.loading,
    retry: () => query.reload().catch(() => {}),
  };
}
