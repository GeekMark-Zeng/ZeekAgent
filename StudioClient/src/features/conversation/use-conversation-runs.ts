import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, text, type RecordValue } from "../../state/records";

export function useConversationRuns(
  messages: RecordValue[],
  current: RecordValue,
  enabled: boolean,
) {
  const { api, connected } = useClient();
  const [history, setHistory] = useState<RecordValue[]>([]);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const loaded = useRef(new Map<string, RecordValue[]>());
  const turns = [
    ...new Set(
      messages.map((message) => text(message.turn_id)).filter(Boolean),
    ),
  ]
    .sort()
    .join("|");
  useEffect(() => {
    if (!connected || !enabled || !turns) return;
    let disposed = false;
    setFailed(false);
    const load = async () => {
      const ids = turns.split("|");
      // Bound simultaneous history requests, including long imported conversations.
      for (let index = 0; index < ids.length; index += 4) {
        const results = await Promise.allSettled(
          ids.slice(index, index + 4).map(async (id) => {
            const saved = loaded.current.get(id);
            if (
              id !== current.turn_id &&
              saved?.every((run) =>
                ["succeeded", "failed", "cancelled"].includes(text(run.status)),
              )
            )
              return saved;
            const rows = await api.list("listTurnRuns", {
              path: { turn_id: id },
            });
            if (!disposed) loaded.current.set(id, rows);
            return rows;
          }),
        );
        if (disposed) return;
        setHistory((previous) => {
          const found = new Map(previous.map((run) => [text(run.id), run]));
          for (const result of results)
            if (result.status === "fulfilled")
              for (const run of result.value)
                if (run.id) found.set(text(run.id), run);
          return [...found.values()];
        });
        if (results.some((result) => result.status === "rejected"))
          setFailed(true);
      }
    };
    void load();
    return () => {
      disposed = true;
    };
  }, [api, connected, enabled, turns, current.id, retry]);
  const found = new Map(history.map((run) => [text(run.id), run]));
  if (
    current.id &&
    number(current.version) >= number(found.get(text(current.id))?.version)
  )
    found.set(text(current.id), current);
  return {
    runs: [...found.values()],
    ready:
      !connected ||
      !enabled ||
      !turns ||
      turns
        .split("|")
        .every(
          (id) =>
            loaded.current.has(id) || (id === current.turn_id && !!current.id),
        ),
    failed,
    retry: () => setRetry((value) => value + 1),
  };
}
