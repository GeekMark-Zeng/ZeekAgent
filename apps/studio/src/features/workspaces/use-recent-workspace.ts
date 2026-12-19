import { useEffect, useMemo, useRef } from "react";
import { useClient } from "../../state/client-context";
import { useCurrentSession, useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { useSessionWorkspaces } from "../conversation/use-session-workspaces";
import { serviceScope } from "../../../../../packages/client-core/service-scope";

function timestamp(row: RecordValue) {
  const value = Date.parse(text(row.updated_at) || text(row.created_at));
  return Number.isFinite(value) ? value : 0;
}

export function useRecentWorkspace(workspaces: RecordValue[], enabled = true) {
  const { endpoint, serviceConnection, selectedSessionId, workspaceId } =
    useClient();
  const session = useCurrentSession(enabled);
  const sessions = useQuery("listSessions", { query: {} }, enabled);
  const current =
    session.row.id === selectedSessionId
      ? session.row
      : sessions.rows.find((row) => row.id === selectedSessionId);
  const rows =
    session.row.id === selectedSessionId
      ? [...sessions.rows, session.row]
      : sessions.rows;
  const resolved = useSessionWorkspaces(enabled ? rows : [], enabled ? workspaces : []);
  const active = [...resolved.values()].filter(
    (row) => row.id && !row.archived && !row.deleted_at,
  );
  const available = new Set(active.map((row) => text(row.id)));
  const scope = serviceScope({ endpoint, serviceConnection });
  const storageKey = `zeek-studio-recent-workspace:${scope}`;
  const saved = useMemo(() => {
    try {
      return localStorage.getItem(storageKey) || "";
    } catch {
      return "";
    }
  }, [storageKey]);
  const remembered = useRef({ scope, id: saved });
  const sessionWorkspace = text(current?.workspace_id);
  const observed = [sessionWorkspace, workspaceId].find((id) =>
    available.has(id),
  );
  useEffect(() => {
    if (remembered.current.scope !== scope)
      remembered.current = { scope, id: saved };
    if (!observed) return;
    remembered.current = { scope, id: observed };
    try {
      localStorage.setItem(storageKey, observed);
    } catch {
      // Keep the current window's preference when storage is unavailable.
    }
  }, [scope, storageKey, saved, observed]);
  const previous =
    remembered.current.scope === scope ? remembered.current.id : saved;
  const recentSession = rows
    .filter(
      (row) =>
        !row.archived &&
        !row.deleted_at &&
        available.has(text(row.workspace_id)),
    )
    .sort((a, b) => timestamp(b) - timestamp(a))[0];
  return (
    observed ||
    (available.has(previous) ? previous : "") ||
    text(recentSession?.workspace_id) ||
    text(active.sort((a, b) => timestamp(b) - timestamp(a))[0]?.id)
  );
}
