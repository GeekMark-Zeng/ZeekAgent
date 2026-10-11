import { useEffect, useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../state/records";
import {
  type RequestOptions,
  downloadFile,
  request,
} from "../../bridge/channel-client";
import { ServiceError } from "../../bridge/protocol";
import { Button, Glyph } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { MarkdownMessage } from "../../MarkdownMessage";
import "./plan-outcome.css";
import { agentModeOptions, implementationMode } from "../shared/agent-modes";
import { MenuSelect } from "../shared/MenuSelect";
import { rememberFirstMode, useModeDefault } from "./mode-defaults";

const attempts = new Map<string, RequestOptions>();
export function PlanOutcome({
  session,
  run,
  onRun,
  allowBuild = true,
}: {
  session: RecordValue;
  run: RecordValue;
  onRun: (id: string) => void;
  allowBuild?: boolean;
}) {
  const { api, connected, endpoint, notice } = useClient();
  const t = useTranslation();
  const defaults = useModeDefault(text(session.workspace_id));
  const agents = useQuery(
    "listAgents",
    session.workspace_id
      ? { query: { workspace_id: text(session.workspace_id) } }
      : {},
  );
  const [selectedMode, setSelectedMode] = useState("");
  const implementation =
    selectedMode ||
    implementationMode(session.mode) ||
    implementationMode(defaults.mode);
  const directory = useQuery(
    "getWorkingCopy",
    {
      path: { copy_id: text(session.working_copy_id) },
    },
    !!session.working_copy_id,
  );
  const phases = records(run.phases).filter(
    (phase) => !phase.generation || phase.generation === run.generation,
  );
  const planned = phases.some(
    (phase) => phase.phase === "plan" && phase.status === "completed",
  );
  const planOnly = phases.some(
    (phase) =>
      phase.phase === "intent" &&
      (phase.status === "completed" || phase.status === "skipped") &&
      record(phase.intent).intent === "plan",
  );
  const ready =
    allowBuild &&
    planned &&
    planOnly &&
    run.status === "succeeded" &&
    !run.workflow_version_id &&
    (!session.active_run_id || session.active_run_id === run.id);
  const operations = useQuery(
    "listRunOperations",
    { path: { run_id: text(run.id) } },
    !!run.id && planned,
  );
  useEffect(() => {
    if (!connected || !planned || !record(operations.data).next_cursor) return;
    let disposed = false;
    const options = { path: { run_id: text(run.id) } };
    void api
      .list("listRunOperations", options)
      .then((items) => {
        if (!disposed)
          api.set("listRunOperations", options, { items, next_cursor: null });
      })
      .catch((error) => {
        if (!disposed) notice(error.message);
      });
    return () => {
      disposed = true;
    };
  }, [api, connected, planned, run.id, operations.data]);
  const files = new Map<string, { path: string; artifact: string }>();
  for (const operation of [...operations.rows].sort((a, b) =>
    text(a.updated_at, text(a.created_at)).localeCompare(
      text(b.updated_at, text(b.created_at)),
    ),
  )) {
    const result = record(operation.result);
    const path = text(result.path).replaceAll("\\", "/");
    if (
      operation.status === "succeeded" &&
      result.status === "succeeded" &&
      (path.startsWith(".plan/") || path === ".plan")
    ) {
      if (text(result.after_file_artifact_id)) {
        files.set(path, {
          path,
          artifact: text(result.after_file_artifact_id),
        });
      } else if (
        ["delete_file", "delete_directory"].includes(
          text(record(operation.normalized_action).tool),
        )
      ) {
        for (const name of files.keys())
          if (name === path || name.startsWith(path + "/")) files.delete(name);
      }
    }
  }
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<{ path: string; content: string }>();
  const [previewing, setPreviewing] = useState("");
  const pending = useRef<number | undefined>(undefined);
  const epoch = useRef(0);
  useEffect(() => {
    epoch.current++;
    pending.current = undefined;
    setBusy(false);
    setPreview(undefined);
    setPreviewing("");
    return () => {
      epoch.current++;
    };
  }, [api, endpoint, connected, session.id, run.id]);
  const current = (generation: number) => epoch.current === generation;
  const build = async () => {
    if (
      !ready ||
      !connected ||
      !implementation ||
      pending.current !== undefined
    )
      return;
    setBusy(true);
    const generation = epoch.current;
    pending.current = generation;
    const key = JSON.stringify([endpoint, session.id, run.id]);
    try {
      let attempt = attempts.get(key);
      if (!attempt) {
        const path = { session_id: text(session.id) };
        const latestRun = record(
          await api.read("getRun", { path: { run_id: text(run.id) } }, true),
        );
        const latest = record(await api.read("getSession", { path }, true));
        if (!current(generation)) return;
        if (
          latestRun.status !== "succeeded" ||
          latestRun.generation !== run.generation ||
          (latest.active_run_id && latest.active_run_id !== run.id)
        )
          throw new Error(
            t("The session changed. Review its current run before building."),
          );
        const mode =
          selectedMode || implementationMode(latest.mode) || implementation;
        if (!defaults.mode) await rememberFirstMode(api, mode);
        if (!current(generation)) return;
        attempt = {
          path,
          requestId: crypto.randomUUID(),
          body: {
            mode,
            busy_action: "reject",
            ...(run.development_id
              ? {
                  development_action: "continue",
                  development_id: run.development_id,
                }
              : {}),
            input: {
              content_blocks: [
                {
                  type: "text",
                  text: "Implement the completed plan in the selected implementation mode. Continue through the authorized implementation and relevant verification. Use the recorded plan and report any remaining blockers.",
                },
              ],
            },
          },
        };
        attempts.set(key, attempt);
      }
      const response = await api.mutate("createTurn", attempt);
      const id = text(record(response.data).run_id);
      if (!id)
        throw new Error(
          t("The background service did not confirm the accepted run."),
        );
      if (current(generation)) {
        attempts.delete(key);
        onRun(id);
      }
    } catch (error) {
      if (
        error instanceof ServiceError &&
        [400, 401, 403, 404, 410, 412, 422, 428, 429].includes(
          error.detail.status ?? 0,
        ) &&
        !["idempotency_conflict", "operation_result_unknown"].includes(
          error.detail.code,
        )
      )
        attempts.delete(key);
      if (current(generation))
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (pending.current === generation) pending.current = undefined;
      if (current(generation)) setBusy(false);
    }
  };
  const open = async (file: { path: string; artifact: string }) => {
    if (!connected) return;
    const generation = epoch.current;
    setPreviewing(file.artifact);
    try {
      const metadata = record(
        (await request("getArtifact", { path: { artifact_id: file.artifact } }))
          .data,
      );
      if (number(metadata.byte_length) > 256 * 1024)
        throw new Error(
          t(
            "This plan is too large to preview. Download it to read the complete file.",
          ),
        );
      const response = await request("getArtifactContent", {
        path: { artifact_id: file.artifact },
      });
      if (!current(generation)) return;
      if (
        response.body_base64 === undefined ||
        response.body_base64.length > 350000
      )
        throw new Error(
          t("Unable to preview this plan. Download it to read the file."),
        );
      const bytes = Uint8Array.from(atob(response.body_base64), (value) =>
        value.charCodeAt(0),
      );
      setPreview({ path: file.path, content: new TextDecoder().decode(bytes) });
    } catch (error) {
      if (current(generation))
        notice(error instanceof Error ? error.message : String(error));
    } finally {
      if (current(generation)) setPreviewing("");
    }
  };
  if (!planned || (!ready && !files.size)) return null;
  return (
    <Localized>
      <section className="plan-outcome" aria-label="Plan outcome">
        <div className="plan-outcome-heading">
          <Glyph name="book" size={16} />
          <strong>{ready ? "Plan ready" : "Saved plan"}</strong>
          {ready && (
            <Button
              primary
              icon="play"
              disabled={!connected || busy || !implementation}
              onClick={() => void build()}
            >
              Build this plan
            </Button>
          )}
        </div>
        {ready && (
          <>
            <p>
              Planning is complete. Start implementation when you are ready.
            </p>
            <MenuSelect
              label="Implementation mode"
              icon="code"
              value={implementation}
              options={[
                ...(!implementation
                  ? [{ value: "", label: t("Choose mode"), disabled: true }]
                  : []),
                ...agentModeOptions(agents.rows, implementation, t).filter(
                  (option) => !["plan", "builtin:plan"].includes(option.value),
                ),
              ]}
              disabled={!connected || busy}
              onChange={setSelectedMode}
            />
          </>
        )}
        {!!files.size && (
          <>
            <p>
              {directory.row.storage_mode === "workspace"
                ? "Plan files are saved directly to the workspace."
                : "Plan files were saved to the execution directory shown in Context."}
            </p>
            {[...files.values()].map((file) => (
              <div className="plan-file-row" key={file.path}>
                <code data-no-i18n>{file.path}</code>
                <Button
                  icon="book"
                  disabled={!connected || !!previewing}
                  onClick={() => void open(file)}
                >
                  View plan
                </Button>
                <Button
                  icon="download"
                  disabled={!connected}
                  onClick={() =>
                    void downloadFile(
                      file.artifact,
                      file.path.split("/").at(-1)!,
                    ).catch((error) => notice(error.message))
                  }
                >
                  Download
                </Button>
              </div>
            ))}
          </>
        )}
        {preview && (
          <div className="plan-preview">
            <div className="plan-file-row">
              <strong data-no-i18n>{preview.path}</strong>
              <Button onClick={() => setPreview(undefined)}>
                Close preview
              </Button>
            </div>
            <div className="plan-preview-content" data-no-i18n>
              <MarkdownMessage text={preview.content} />
            </div>
          </div>
        )}
      </section>
    </Localized>
  );
}
