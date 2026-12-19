import { useEffect, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";

export function useConversationRuns(
  messages: RecordValue[],
  current: RecordValue,
  sessionId: string,
) {
  const { api, connected } = useClient();
  const [history, setHistory] = useState<{ key: string; runs: RecordValue[] }>({
    key: "",
    runs: [],
  });
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);
  const turns = [
    ...new Set(
      messages.map((message) => text(message.turn_id)).filter(Boolean),
    ),
  ]
    .sort()
    .join("|");
  const key = `${sessionId}:${current.id || ""}:${turns}`;
  const enabled = connected && !!sessionId && !!turns;
  useEffect(() => {
    if (!enabled) return;
    let disposed = false;
    setFailed(false);
    void api
      .list("listSessionRuns", {
        path: { session_id: sessionId },
        query: { limit: 100 },
      })
      .then((runs) => {
        if (!disposed) setHistory({ key, runs });
      })
      .catch(() => {
        if (!disposed) setFailed(true);
      });
    return () => {
      disposed = true;
    };
  }, [api, enabled, key, sessionId, retry]);
  const found = new Map(
    (history.key === key ? history.runs : []).map((run) => [text(run.id), run]),
  );
  if (
    current.id &&
    number(current.version) >= number(found.get(text(current.id))?.version)
  )
    found.set(text(current.id), current);
  return {
    runs: [...found.values()],
    ready:
      !enabled ||
      history.key === key ||
      (!!current.id && turns.split("|").every((id) => id === current.turn_id)),
    failed,
    retry: () => setRetry((value) => value + 1),
  };
}
