import { useEffect, useRef } from "react";
import type { CoreApi } from "../../state/api";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Localized, useTranslation } from "../../i18n";
import { Button, Glyph } from "../../ui";
import "./task-controls.css";

const switchRequests = new Map<string, string>();
const statusLabels: Record<string, string> = {
  preparing: "Preparing mode switch",
  draining: "Saving progress before switching",
  waiting_processes: "Waiting for running commands",
  waiting_input: "Answer the pending question to continue switching",
  waiting_approval: "Review the pending approval to continue switching",
  recovery_required: "Recovery required before switching",
  completed: "Mode switched",
  failed: "Mode switch failed",
};

export function modeSwitchPending(status: unknown) {
  return (
    typeof status === "string" &&
    !!statusLabels[status] &&
    !["completed", "failed"].includes(status)
  );
}

export async function switchRunMode(
  api: CoreApi,
  run: RecordValue,
  target: string,
) {
  const path = { run_id: text(run.id) };
  const body = {
    expected_version: number(run.version),
    expected_generation: number(run.generation),
    target_mode: target,
  };
  const identity = JSON.stringify([run.id, body]);
  const requestId = switchRequests.get(identity) || crypto.randomUUID();
  switchRequests.set(identity, requestId);
  const response = await api.mutate("switchRunMode", {
    path,
    body,
    headers: versionHeaders(run),
    requestId,
  });
  switchRequests.delete(identity);
  api.set("getRunModeSwitch", { path }, response.data);
}

export function RunModeSwitchStatus({
  run,
  onRun,
  onPending,
}: {
  run: RecordValue;
  onRun: (id: string) => void;
  onPending: (pending: boolean) => void;
}) {
  const { api, connected, endpoint, notice, openAction } = useClient();
  const t = useTranslation();
  const path = { run_id: text(run.id) };
  const handoff = useQuery("getRunModeSwitch", { path }, !!run.id);
  const status = text(handoff.row.status);
  const pending = modeSwitchPending(status);
  const adopted = useRef("");
  useEffect(() => {
    onPending(pending);
    return () => onPending(false);
  }, [pending, onPending]);
  useEffect(() => {
    if (!connected || !pending || !run.id) return;
    const timer = window.setInterval(() => {
      void api
        .read("getRunModeSwitch", { path: { run_id: text(run.id) } }, true)
        .catch(() => {});
    }, 1500);
    return () => window.clearInterval(timer);
  }, [api, connected, endpoint, run.id, pending]);
  useEffect(() => {
    const target = text(handoff.row.target_run_id);
    if (status === "completed" && target && adopted.current !== target) {
      adopted.current = target;
      api.refresh("getSession");
      onRun(target);
    }
  }, [api, status, handoff.row.target_run_id, onRun]);
  const stopCommand = async (id: string) => {
    try {
      const process = record(
        await api.read("getProcess", { path: { process_id: id } }, true),
      );
      openAction({
        operation: "stopProcess",
        options: { path: { process_id: id }, headers: versionHeaders(process) },
        initial: {
          expected_version: number(process.version),
          expected_generation:
            typeof process.generation === "number" ? process.generation : null,
        },
      });
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  if (!statusLabels[status]) return null;
  const processIds = Array.isArray(handoff.row.pending_process_ids)
    ? handoff.row.pending_process_ids
    : [];
  return (
    <Localized>
      <div className="mode-switch-status" role="status">
        <Glyph
          name={
            status === "completed"
              ? "check"
              : status === "recovery_required" || status === "failed"
                ? "warning"
                : "clock"
          }
        />
        <div>
          <strong>{t(statusLabels[status])}</strong>
          <span data-no-i18n>
            {text(handoff.row.target_mode) === "deepbuild"
              ? "DeepBuild"
              : "UltraBuild"}
          </span>
          {!!handoff.row.reason && (
            <p data-no-i18n>{text(handoff.row.reason)}</p>
          )}
          {status === "waiting_processes" && (
            <p>
              Commands keep running until they finish or you explicitly stop
              them.
            </p>
          )}
          {processIds.map(
            (id) =>
              typeof id === "string" && (
                <Button
                  key={id}
                  icon="stop"
                  disabled={!connected}
                  onClick={() => void stopCommand(id)}
                >
                  Review stopping command
                </Button>
              ),
          )}
        </div>
      </div>
    </Localized>
  );
}
