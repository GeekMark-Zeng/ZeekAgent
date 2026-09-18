import { useCallback, useEffect, useState } from "react";
import { desktopAvailable } from "../../bridge/channel-client";
import {
  inspectWorkspaceDirectories,
  type DirectoryStatus,
  type WorkspaceDirectory,
} from "../../bridge/workspace-directories";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";

export function useWorkspaceAvailability(rows: RecordValue[]) {
  const { connected, endpoint } = useClient();
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    states: Record<string, DirectoryStatus>;
  }>();
  const directories = JSON.stringify(
    rows
      .filter((row) => row.id && row.root_path)
      .map((row) => ({
        workspace_id: text(row.id),
        root_path: text(row.root_path),
      }))
      .sort((a, b) => a.workspace_id.localeCompare(b.workspace_id)),
  );
  const key = `${endpoint}:${directories}`;
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    if (!connected || !desktopAvailable()) return;
    const controller = new AbortController();
    const request: WorkspaceDirectory[] = JSON.parse(directories);
    void inspectWorkspaceDirectories(request, controller.signal)
      .then((items) => {
        if (!controller.signal.aborted)
          setResult({
            key,
            states: Object.fromEntries(
              items.map((item) => [item.workspace_id, item.status]),
            ),
          });
      })
      .catch(() => {
        // A failed check is not evidence that a directory has been deleted.
        if (!controller.signal.aborted) setResult({ key, states: {} });
      });
    return () => controller.abort();
  }, [connected, key, directories, revision]);
  useEffect(() => {
    const visible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", visible);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [refresh]);
  return {
    availability: connected && result?.key === key ? result.states : {},
    refreshAvailability: refresh,
  };
}
