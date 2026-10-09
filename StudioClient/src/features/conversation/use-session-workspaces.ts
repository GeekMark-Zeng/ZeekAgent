import { useEffect, useMemo, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import type { QueryState } from "../../state/api";

export function useSessionWorkspaces(
  sessions: RecordValue[],
  workspaces: RecordValue[],
) {
  const { api, connected } = useClient();
  const idsKey = JSON.stringify(
    [
      ...new Set(
        [
          ...sessions.map((session) => text(session.workspace_id)),
          ...workspaces.map((workspace) => text(workspace.id)),
        ].filter(Boolean),
      ),
    ].sort(),
  );
  const entries = useMemo(
    () =>
      (JSON.parse(idsKey) as string[]).map((id) => ({
        id,
        key: api.key("getWorkspace", { path: { workspace_id: id } }),
      })),
    [api, idsKey],
  );
  const snapshot = useMemo(() => {
    let previous: QueryState[] = [];
    return () => {
      const next = entries.map(({ key }) => api.snapshot(key));
      if (
        next.length !== previous.length ||
        next.some((state, index) => state !== previous[index])
      )
        previous = next;
      return previous;
    };
  }, [api, entries]);
  const cached = useSyncExternalStore(api.subscribe, snapshot);
  const resolved = new Map(
    workspaces.map((workspace) => [text(workspace.id), workspace]),
  );
  entries.forEach(({ id }, index) => {
    const fresh = record(cached[index].data);
    const supplied = resolved.get(id);
    if (
      fresh.id === id &&
      (!supplied || number(fresh.version) >= number(supplied.version))
    )
      resolved.set(id, fresh);
  });
  const missing = JSON.stringify(
    entries
      .filter(
        ({ id }) =>
          !workspaces.some(
            (workspace) =>
              workspace.id === id && workspace.name && workspace.name !== id,
          ),
      )
      .map(({ id }) => id),
  );
  useEffect(() => {
    if (!connected) return;
    const subscriptions = (JSON.parse(missing) as string[]).map((id) => {
      const options = { path: { workspace_id: id } };
      const unwatch = api.watch("getWorkspace", options);
      void api.read("getWorkspace", options).catch(() => {});
      return unwatch;
    });
    return () => subscriptions.forEach((unwatch) => unwatch());
  }, [api, connected, missing]);
  return resolved;
}
