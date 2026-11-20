import { useCallback, useEffect, useState } from "react";
import type { WorkspaceAvailability } from "../../contracts/models/WorkspaceAvailability";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../state/records";
import { serviceScope } from "../../state/service-scope";

export type DirectoryStatus = WorkspaceAvailability["status"];
const states: DirectoryStatus[] = [
  "available",
  "missing",
  "inaccessible",
  "changed",
  "unknown",
];
export function directoryLabel(status: DirectoryStatus | undefined) {
  return status === "missing"
    ? "Directory not found"
    : status === "inaccessible"
      ? "Directory access denied"
      : status === "changed"
        ? "Directory changed"
        : status === "unknown"
          ? "Directory status unknown"
          : "Checking directory…";
}

export function useWorkspaceAvailability(rows: RecordValue[]) {
  const client = useClient();
  const { api, connected } = client;
  const [checking, setChecking] = useState(false);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{
    key: string;
    states: Record<string, DirectoryStatus>;
  }>();
  const directories = JSON.stringify(
    rows
      .filter((row) => row.id && !row.deleted_at)
      .map((row) => ({
        workspace_id: text(row.id),
        root_path: text(row.root_path),
        version: row.version,
      }))
      .sort((a, b) => a.workspace_id.localeCompare(b.workspace_id)),
  );
  const key = JSON.stringify([
    serviceScope(client),
    client.endpoint,
    api.connectionGeneration,
    directories,
  ]);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    if (!connected || directories === "[]") return;
    const controller = new AbortController();
    const directoriesToCheck: { workspace_id: string }[] =
      JSON.parse(directories);
    setChecking(true);
    const inspect = async () => {
      const results: Record<string, DirectoryStatus> = {};
      for (let offset = 0; offset < directoriesToCheck.length; offset += 8) {
        if (controller.signal.aborted) return results;
        await Promise.all(
          directoriesToCheck
            .slice(offset, offset + 8)
            .map(async ({ workspace_id }) => {
              try {
                const data = record(
                  await api.readFresh("getWorkspaceAvailability", {
                    path: { workspace_id },
                  }),
                );
                results[workspace_id] = states.includes(
                  data.status as DirectoryStatus,
                )
                  ? (data.status as DirectoryStatus)
                  : "unknown";
              } catch {
                results[workspace_id] = "unknown";
              }
            }),
        );
      }
      return results;
    };
    void inspect()
      .then((states) => {
        if (!controller.signal.aborted)
          setResult({
            key,
            states,
          });
      })
      .finally(() => {
        if (!controller.signal.aborted) setChecking(false);
      });
    return () => controller.abort();
  }, [api, connected, key, directories, revision]);
  const hasDirectories = directories !== "[]";
  useEffect(() => {
    if (!connected || !hasDirectories) return;
    const visible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", visible);
    const timer = window.setInterval(visible, 20000);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", visible);
      window.clearInterval(timer);
    };
  }, [refresh, connected, hasDirectories]);
  return {
    availability: connected && result?.key === key ? result.states : {},
    refreshAvailability: refresh,
    checking: connected && hasDirectories && checking,
  };
}
