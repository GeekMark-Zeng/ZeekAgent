import { useEffect, useState } from "react";
import { subscribe } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";

export function useWorkspaceFileEvents(workspaceId: string) {
  const { api, connected, endpoint } = useClient();
  const scope = `${endpoint}:${workspaceId}`;
  const [state, setState] = useState<{
    scope: string;
    ready: boolean;
    error?: string;
  }>();
  useEffect(() => {
    if (!connected || !workspaceId) return;
    let opened = false;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const deadline = setTimeout(() => {
      if (!disposed && !opened)
        setState({
          scope,
          ready: true,
          error: "Live file updates are unavailable.",
        });
    }, 5000);
    const options = {
      path: { workspace_id: workspaceId },
      query: { limit: 200 },
    };
    const stop = subscribe({ workspace_id: workspaceId }, (event) => {
      if (disposed) return;
      if (event.type === "stream_event") {
        if (event.event.payload?.workspace_id !== workspaceId) return;
        if (event.event.type === "workspace.watch_ready") {
          clearTimeout(deadline);
          if (
            opened ||
            api.snapshot(api.key("getWorkspaceGitChanges", options)).loaded
          )
            api.invalidate("getWorkspaceGitChanges", options);
          opened = true;
          setState({ scope, ready: true });
        } else if (event.event.type === "workspace.files_changed" && !timer) {
          timer = setTimeout(() => {
            timer = undefined;
            api.invalidate("getWorkspaceGitChanges", options);
          }, 150);
        }
      } else if (
        event.type === "stream_state" &&
        ["failed", "reconnecting"].includes(event.state)
      ) {
        clearTimeout(deadline);
        setState({
          scope,
          ready: true,
          error: event.error?.message || "Live file updates are unavailable.",
        });
      }
    });
    return () => {
      disposed = true;
      clearTimeout(deadline);
      clearTimeout(timer);
      stop();
    };
  }, [api, connected, scope, workspaceId]);
  return state?.scope === scope
    ? state
    : { ready: !workspaceId, error: undefined };
}
