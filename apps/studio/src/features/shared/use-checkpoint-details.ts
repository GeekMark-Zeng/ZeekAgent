import { useEffect, useState } from "react";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import type { Schemas } from "../../../../../packages/client-sdk/generated/models";
import { useClient } from "../../state/client-context";
import { usePanelVisible } from "../docking/panel-visibility";

export interface CheckpointTarget {
  sessionId: string;
  runId: string;
  checkpointId: string;
}
type Section = Schemas["CheckpointDetails"]["section"];
type Details = Pick<Schemas["CheckpointDetails"], "items" | "paths">;

async function readSection(
  target: CheckpointTarget,
  section: Section,
  signal: AbortSignal,
): Promise<Details> {
  const result: Details = { items: [], paths: [] };
  let offset = 0;
  let total: number | undefined;
  for (;;) {
    signal.throwIfAborted();
    const { data: page } = await request("getCheckpointDetails", {
      path: {
        session_id: target.sessionId,
        checkpoint_id: target.checkpointId,
      },
      query: {
        run_id: target.runId, section, offset, limit: 100,
        ...((section === "blocked" || section === "failed") && { include_reasons: true }),
      },
      signal,
    });
    if (
      !page ||
      page.session_id !== target.sessionId ||
      page.source_run_id !== target.runId ||
      page.checkpoint_id !== target.checkpointId ||
      page.section !== section ||
      (total !== undefined && page.total !== total)
    )
      throw new Error(
        "The checkpoint details do not match the selected record.",
      );
    total = page.total;
    result.items.push(...page.items);
    result.paths.push(...page.paths);
    const loaded =
      section === "paths" ? result.paths.length : result.items.length;
    if (page.next_offset === null && loaded === total) return result;
    if (page.next_offset !== loaded || loaded <= offset || loaded >= total)
      throw new Error("The checkpoint details could not be read completely.");
    offset = loaded;
  }
}

export function useCheckpointDetails(
  target: CheckpointTarget | undefined,
  section: Section | undefined,
) {
  const { api, connected, endpoint } = useClient();
  const visible = usePanelVisible();
  const { sessionId = "", runId = "", checkpointId = "" } = target ?? {};
  const key = JSON.stringify([
    endpoint,
    sessionId,
    runId,
    checkpointId,
    section,
  ]);
  const [result, setResult] = useState<{
    key: string;
    api: typeof api;
    data?: Details;
    error?: string;
  }>();
  const [attempt, setAttempt] = useState(0);
  const current =
    result?.key === key && result.api === api ? result : undefined;
  const data = current?.data;
  useEffect(() => {
    if (!connected) {
      setResult(undefined);
      return;
    }
    if (!visible || !section || !sessionId || !checkpointId || !runId || data)
      return;
    const controller = new AbortController();
    setResult({ key, api });
    void readSection(
      { sessionId, runId, checkpointId },
      section,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) setResult({ key, api, data: value });
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          setResult({
            key,
            api,
            error: error instanceof Error ? error.message : String(error),
          });
      });
    return () => controller.abort();
  }, [
    api,
    connected,
    visible,
    key,
    sessionId,
    runId,
    checkpointId,
    section,
    data,
    attempt,
  ]);
  return { data, error: current?.error, retry: () => setAttempt((v) => v + 1) };
}
