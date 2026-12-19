import { useCallback, useEffect, useRef, useState } from "react";
import type { WorkspaceAvailability } from "../../../../../packages/client-sdk/generated/models/WorkspaceAvailability";
import type { CoreApi } from "../../../../../packages/client-core/api";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { serviceScope } from "../../../../../packages/client-core/service-scope";

export type DirectoryStatus = WorkspaceAvailability["status"];
const states: DirectoryStatus[] = [
  "available",
  "missing",
  "inaccessible",
  "changed",
  "unknown",
];
const concurrentDirectoryChecks = 8;

async function inspectDirectory(
  api: CoreApi,
  workspaceId: string,
  version: number | undefined,
  signal: AbortSignal,
): Promise<DirectoryStatus> {
  const options = { path: { workspace_id: workspaceId } };
  try {
    for (let attempt = 0; attempt < 2 && !signal.aborted; attempt++) {
      const data = record(
        await api.readFresh("getWorkspaceAvailability", options),
      );
      if (
        version !== undefined &&
        typeof data.workspace_version === "number" &&
        data.workspace_version < version
      )
        continue;
      return states.includes(data.status as DirectoryStatus)
        ? (data.status as DirectoryStatus)
        : "unknown";
    }
  } catch {
    // A failed probe cannot establish that the directory is missing.
  }
  return "unknown";
}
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
  const inspected = useRef(new Map<string, DirectoryStatus>());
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
  const scope = JSON.stringify([serviceScope(client), client.endpoint, api.connectionGeneration]);
  const key = JSON.stringify([scope, directories]);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  // Reuse checks only within the same refresh cycle and connection.
  useEffect(() => {
    inspected.current.clear();
  }, [api, connected, scope, revision]);
  useEffect(() => {
    if (!connected || directories === "[]") {
      inspected.current.clear();
      return;
    }
    const controller = new AbortController();
    const visible: { workspace_id: string; root_path: string; version?: number }[] = JSON.parse(directories);
    const retained = new Map<string, DirectoryStatus>();
    const known: Record<string, DirectoryStatus> = {};
    const directoriesToCheck = visible.filter(directory => {
      const identity = JSON.stringify(directory);
      const status = inspected.current.get(identity);
      if (!status) return true;
      retained.set(identity, status);
      known[directory.workspace_id] = status;
      return false;
    });
    inspected.current = retained;
    if (retained.size) setResult({ key, states: known });
    setChecking(directoriesToCheck.length > 0);
    let next = 0;
    let changed: Record<string, DirectoryStatus> = {};
    let timer: number | undefined;
    const publish = () => {
      window.clearTimeout(timer);
      timer = undefined;
      const batch = changed;
      if (controller.signal.aborted || !Object.keys(batch).length) return;
      changed = {};
      setResult(previous => {
        const states = previous?.key === key ? previous.states : {};
        if (previous?.key === key && Object.entries(batch).every(([id, state]) => states[id] === state))
          return previous;
        return { key, states: { ...states, ...batch } };
      });
    };
    const inspect = async () => {
      while (!controller.signal.aborted && next < directoriesToCheck.length) {
        const directory = directoriesToCheck[next++];
        const { workspace_id, version } = directory;
        const status = await inspectDirectory(api, workspace_id, version, controller.signal);
        if (controller.signal.aborted) return;
        retained.set(JSON.stringify(directory), status);
        changed[workspace_id] = status;
        timer ??= window.setTimeout(publish, 16);
      }
    };
    const workers = Math.min(concurrentDirectoryChecks, directoriesToCheck.length);
    void Promise.all(Array.from({ length: workers }, inspect)).finally(() => {
      if (controller.signal.aborted) return;
      publish();
      setChecking(false);
    });
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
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
