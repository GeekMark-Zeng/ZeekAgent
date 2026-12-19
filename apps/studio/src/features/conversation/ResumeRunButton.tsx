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
import { IconButton } from "../../../../../packages/design-system/ui";

export function ResumeRunButton({
  run,
  blocked,
  onRun,
}: {
  run: RecordValue;
  blocked: boolean;
  onRun: (id: string) => void;
}) {
  const { api, connected, notice } = useClient();
  const pending = useRef(false);
  const [resuming, setResuming] = useState(false);
  const ready =
    run.status === "paused" &&
    run.checkpoint_sync === "confirmed" &&
    !!run.checkpoint_ref;
  const resume = async () => {
    if (!ready || blocked || !connected || pending.current) return;
    pending.current = true;
    setResuming(true);
    const path = { run_id: text(run.id) };
    try {
      const response = await request("getRun", { path });
      const latest = record(response.data);
      api.set("getRun", { path }, latest);
      if (
        latest.id !== run.id ||
        latest.status !== "paused" ||
        latest.checkpoint_sync !== "confirmed" ||
        !latest.checkpoint_ref
      ) {
        notice("Run state changed. Review its latest status.");
        return;
      }
      const accepted = await request("resumeRun", {
        path,
        headers: versionHeaders(latest, response.headers.etag),
        body: {
          expected_version: number(latest.version),
          expected_generation: number(latest.generation),
          action: "continue",
          checkpoint_ref: latest.checkpoint_ref,
        },
      });
      onRun(text(record(accepted.data).run_id, path.run_id));
      api.refresh("getRun");
      api.refresh("getSession");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
      api.refresh("getRun");
    } finally {
      pending.current = false;
      setResuming(false);
    }
  };
  return (
    <IconButton
      className="send-button"
      icon="play"
      label={resuming ? "Resuming run…" : "Resume run"}
      disabled={!ready || blocked || !connected || resuming}
      onClick={() => void resume()}
    />
  );
}
