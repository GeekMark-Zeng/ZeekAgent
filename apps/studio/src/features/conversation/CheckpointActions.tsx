import { useRef, useState } from "react";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { useClient } from "../../state/client-context";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";

export function CheckpointActions({ run }: { run: RecordValue }) {
  const { api, connected, notice, openAction } = useClient();
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const ready = run.checkpoint_sync === "confirmed" && !!run.checkpoint_ref;
  const resume = async () => {
    if (pending.current || !connected || !ready) return;
    pending.current = true;
    setBusy(true);
    setProblem("");
    const path = { run_id: text(run.id) };
    try {
      const response = await request("getRun", { path });
      const latest = record(response.data);
      api.set("getRun", { path }, latest);
      if (
        latest.id !== run.id ||
        latest.generation !== run.generation ||
        latest.status !== run.status ||
        !["failed", "paused", "cancelled"].includes(text(latest.status)) ||
        latest.checkpoint_sync !== "confirmed" ||
        !latest.checkpoint_ref
      ) {
        throw new Error("Run state changed. Review its latest status.");
      }
      await request("resumeRun", {
        path,
        headers: versionHeaders(latest, response.headers.etag),
        body: {
          expected_version: number(latest.version),
          expected_generation: number(latest.generation),
          action: "continue",
          checkpoint_ref: latest.checkpoint_ref,
        },
      });
      api.refresh();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setProblem(message);
      notice(message);
      api.refresh("getRun");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="checkpoint-actions">
        <p className="muted small">
          Continue preserves the saved execution and completed operations.
          Safety checks run before it starts.
        </p>
        {run.status === "failed" && (
          <p className="muted small">
            Restart creates a new execution and may repeat completed work.
          </p>
        )}
        {problem && (
          <>
            <p role="status" data-no-i18n>
              {problem}
            </p>
            <Button
              icon="activity"
              onClick={() =>
                openAction({
                  operation: "listRunOperations",
                  options: { path: { run_id: text(run.id) } },
                })
              }
            >
              Review operation results
            </Button>
          </>
        )}
        <div className="decision-actions">
          {run.status === "failed" && (
            <Button
              icon="refresh"
              disabled={!connected || busy || !run.turn_id}
              onClick={() =>
                openAction({
                  operation: "retryTurn",
                  options: { path: { turn_id: text(run.turn_id) } },
                  initial: { retry_of_run_id: run.id },
                })
              }
            >
              Restart task
            </Button>
          )}
          <Button
            icon="play"
            primary
            disabled={!ready || !connected || busy}
            onClick={() => void resume()}
          >
            {busy ? "Checking checkpoint…" : "Continue from checkpoint"}
          </Button>
        </div>
      </div>
    </Localized>
  );
}
