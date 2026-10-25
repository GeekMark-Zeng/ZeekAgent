import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { RequestOptions } from "../../bridge/channel-client";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { usePanelVisible } from "../docking/panel-visibility";

export type ChangeSource = "git" | "agent";
export const changeFileKey = (file: RecordValue) =>
  `${text(file.area)}:${text(file.path)}`;

interface Continuation {
  base: unknown;
  scope: string;
  files: RecordValue[];
  next?: number;
  loading: boolean;
  error?: string;
}

export function useChangeOverview(
  source: ChangeSource,
  identifier: string,
  runStatus: string,
) {
  const { api, connected, endpoint } = useClient();
  const visible = usePanelVisible();
  const enabled = visible && connected && !!identifier;
  const operation =
    source === "git" ? "getWorkspaceGitChanges" : "getRunChanges";
  const options = useMemo<RequestOptions>(
    () => ({
      path: { [source === "git" ? "workspace_id" : "run_id"]: identifier },
      query: { limit: 200 },
    }),
    [source, identifier],
  );
  const key = api.key(operation, options);
  const scope = `${endpoint}:${key}`;
  const query = useQuery(operation, options, enabled);
  const [extra, setExtra] = useState<Continuation>();
  const serial = useRef(0);
  const current = useRef(scope);
  current.current = scope;
  const refresh = useCallback(() => {
    if (!enabled) return;
    serial.current++;
    setExtra(undefined);
    if (!api.snapshot(key).loading)
      void api.read(operation, options, true).catch(() => {});
  }, [api, enabled, key, operation, options]);

  useEffect(() => {
    if (!enabled) return;
    if (api.snapshot(key).loaded) refresh();
    window.addEventListener("focus", refresh);
    return () => {
      serial.current++;
      window.removeEventListener("focus", refresh);
      if (!api.snapshot(key).loading) api.evict(operation, options);
    };
  }, [api, enabled, scope, key, operation, options, refresh]);

  const previous = useRef({ scope, runStatus });
  useEffect(() => {
    const old = previous.current;
    previous.current = { scope, runStatus };
    if (
      enabled &&
      source === "agent" &&
      old.scope === scope &&
      old.runStatus !== runStatus
    ) {
      serial.current++;
      setExtra(undefined);
      void api.read(operation, options, true).catch(() => {});
    }
  }, [api, enabled, scope, source, runStatus, operation, options]);

  const continuation =
    extra?.scope === scope && extra.base === query.data ? extra : undefined;
  const files = [...records(query.row.files), ...(continuation?.files ?? [])];
  const next = continuation
    ? continuation.next
    : typeof query.row.next_offset === "number"
      ? query.row.next_offset
      : undefined;
  const loadMore = async () => {
    if (
      !enabled ||
      next === undefined ||
      continuation?.loading ||
      query.loading
    )
      return;
    const requestSerial = ++serial.current;
    const base = query.data;
    const previousFiles = continuation?.files ?? [];
    const pageOptions: RequestOptions = {
      ...options,
      query: { limit: 200, offset: next, revision: text(query.row.revision) },
    };
    setExtra({ scope, base, files: previousFiles, next, loading: true });
    try {
      const page = record(await api.read(operation, pageOptions, true));
      if (
        current.current !== scope ||
        serial.current !== requestSerial ||
        api.snapshot(key).data !== base
      )
        return;
      if (
        page.revision !== query.row.revision ||
        (typeof page.next_offset === "number" && page.next_offset <= next)
      ) {
        throw new Error(
          "Changes were updated. Refresh the list before loading more.",
        );
      }
      const seen = new Set(files.map(changeFileKey));
      setExtra({
        scope,
        base,
        loading: false,
        files: [
          ...previousFiles,
          ...records(page.files).filter((file) => {
            const id = changeFileKey(file);
            if (seen.has(id)) return false;
            seen.add(id);
            return true;
          }),
        ],
        next:
          typeof page.next_offset === "number" ? page.next_offset : undefined,
      });
    } catch (failure) {
      if (
        current.current === scope &&
        serial.current === requestSerial &&
        api.snapshot(key).data === base
      ) {
        setExtra({
          scope,
          base,
          files: previousFiles,
          next,
          loading: false,
          error: failure instanceof Error ? failure.message : String(failure),
        });
      }
    } finally {
      api.evict(operation, pageOptions);
    }
  };
  return {
    ...query,
    files,
    next,
    refresh,
    loadMore,
    moreLoading: continuation?.loading,
    moreError: continuation?.error,
  };
}
