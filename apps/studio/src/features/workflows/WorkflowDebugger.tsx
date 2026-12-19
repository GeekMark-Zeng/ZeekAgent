import { useEffect, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { useRunStream } from "../../state/use-run-stream";
import {
  record,
  records,
  text,
  number,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Badge, Button, Field, Glyph } from "../../../../../packages/design-system/ui";
import { DataView } from "../shared/DataView";
import { SchemaFields } from "../shared/SchemaFields";
import { ApprovalCard, QuestionCard } from "../conversation/PendingDecisions";
import { debugControl } from "./workflow-model";
import { Localized } from "../../../../../packages/design-system/i18n";
export interface Decorations {
  statuses: Record<string, string>;
  breakpoints: RecordValue[];
}
export function WorkflowDebugger({
  runId,
  onDecorations,
}: {
  runId: string;
  onDecorations: (value: Decorations) => void;
}) {
  const { api, openAction, notice, selectSession } = useClient();
  const stream = useRunStream(runId);
  const latest = useQuery("getRun", { path: { run_id: runId } }, !!runId);
  const run =
    number(latest.row.version) > number(stream.run.version)
      ? latest.row
      : stream.run;
  const [graphPath, setGraphPath] = useState<string[]>([]);
  const [checkpointId, setCheckpointId] = useState("");
  const [requestBusy, setBusy] = useState(false);
  const [acceptedVersion, setAcceptedVersion] = useState<number | null>(null);
  const dispatching =
    acceptedVersion !== null && number(run.version) <= acceptedVersion;
  const busy = requestBusy || dispatching;
  const state = useQuery(
    "getDebugState",
    {
      path: { run_id: runId },
      query: {
        ...(graphPath.length ? { graph_path: graphPath } : {}),
        ...(checkpointId ? { checkpoint_id: checkpointId } : {}),
      },
    },
    !!runId && !!run.checkpoint_ref,
  );
  const breakpoints = useQuery(
    "getBreakpoints",
    { path: { run_id: runId } },
    !!runId,
  );
  const paused =
    run.status === "paused" &&
    run.checkpoint_sync === "confirmed" &&
    graphPath.length === 0;
  const editable =
    (paused || run.status === "waiting_input") &&
    run.checkpoint_sync === "confirmed" &&
    graphPath.length === 0;
  const pending = stream.questions.filter(
    (question) => question.status === "pending",
  );
  const capabilities = Array.isArray(state.row.debug_capabilities)
    ? state.row.debug_capabilities
    : [];
  useEffect(() => {
    const statuses: Record<string, string> = {};
    for (const event of stream.events) {
      if (event.type !== "workflow.node") continue;
      const payload = event.payload;
      if (Array.isArray(payload.graph_path) && payload.graph_path.length)
        continue;
      statuses[text(payload.node_id)] = text(payload.status);
    }
    onDecorations({
      statuses,
      breakpoints: records(breakpoints.row.breakpoints),
    });
  }, [stream.revision, breakpoints.data, onDecorations]);
  const control = async (operation: "stepWorkflow" | "resumeRun") => {
    setBusy(true);
    try {
      const body = debugControl(run, state.row);
      const response = await api.mutate(operation, {
        path: { run_id: runId },
        headers: versionHeaders(run),
        body: {
          ...body,
          ...(operation === "resumeRun" ? { action: "continue" } : {}),
        },
      });
      setAcceptedVersion(number(record(response.data).version));
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const edit = (mode: "update" | "skip") => {
    try {
      openAction({
        operation: "updateDebugState",
        options: { path: { run_id: runId }, headers: versionHeaders(run) },
        initial: {
          ...debugControl(run, state.row, mode === "skip"),
          mode,
          ...(mode === "update"
            ? { values: {} }
            : {
                node_id: Array.isArray(state.row.next_nodes)
                  ? state.row.next_nodes[0] || ""
                  : "",
                replacement_output: {},
              }),
        },
      });
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <Localized>
      <div className="workflow-debug">
        <div>
          <strong>
            <Glyph name="activity" />
            Debugger
          </strong>
          <Badge tone={run.status === "succeeded" ? "green" : "amber"}>
            {dispatching ? "Queued" : text(run.status, "Not running")}
          </Badge>
          <span className="muted small">
            Super-step {number(state.row.superstep)}
          </span>
        </div>
        <div className="actions">
          <Button
            icon="right"
            disabled={
              busy ||
              !paused ||
              !capabilities.includes("step") ||
              pending.length > 0 ||
              !!checkpointId
            }
            onClick={() => void control("stepWorkflow")}
          >
            Step
          </Button>
          <Button
            icon="play"
            disabled={busy || !paused || pending.length > 0 || !!checkpointId}
            onClick={() => void control("resumeRun")}
          >
            Continue
          </Button>
          <Button
            icon="stop"
            disabled={
              !runId ||
              ["succeeded", "failed", "cancelled"].includes(text(run.status))
            }
            onClick={() =>
              openAction({
                operation: "cancelRun",
                options: {
                  path: { run_id: runId },
                  headers: versionHeaders(run),
                },
                initial: {
                  expected_version: run.version,
                  expected_generation: run.generation,
                },
              })
            }
          >
            Stop
          </Button>
          <Button
            icon="edit"
            disabled={
              busy ||
              !paused ||
              !capabilities.includes("update") ||
              pending.length > 0 ||
              !!checkpointId
            }
            onClick={() => edit("update")}
          >
            Apply state
          </Button>
          <Button
            icon="skip"
            disabled={
              busy ||
              !editable ||
              !capabilities.includes("update") ||
              pending.length > 1 ||
              !!checkpointId
            }
            onClick={() => edit("skip")}
          >
            Skip node
          </Button>
          <Button
            icon="activity"
            disabled={!runId}
            onClick={() =>
              openAction({
                operation: "setBreakpoints",
                options: {
                  path: { run_id: runId },
                  headers: versionHeaders(breakpoints.row),
                },
                initial: { breakpoints: breakpoints.row.breakpoints || [] },
              })
            }
          >
            Breakpoints
          </Button>
          <Button
            icon="menu"
            disabled={!run.session_id}
            onClick={() => selectSession(text(run.session_id))}
          >
            Open session
          </Button>
        </div>
      </div>
      {runId && (
        <div className="state-inspector">
          <div>
            <div className="schema-heading">
              <h4>Public state</h4>
              <Button
                icon="refresh"
                onClick={() =>
                  void state.reload().catch((error) => notice(error.message))
                }
              >
                Refresh
              </Button>
            </div>
            {state.error && (
              <p className="error-panel">{state.error.message}</p>
            )}
            <DataView value={state.row.values} />
          </div>
          <div>
            <h4>Execution boundary</h4>
            <p>
              Only fields listed as editable can be changed at a confirmed
              checkpoint. Parallel nodes advance together.
            </p>
            <Field label="Checkpoint">
              <input
                value={checkpointId}
                placeholder="Current checkpoint"
                onChange={(event) => setCheckpointId(event.target.value)}
              />
            </Field>
            <SchemaFields
              label="Subgraph path"
              schema={{ type: "array", items: { type: "string" } }}
              value={graphPath}
              onChange={(value) =>
                setGraphPath(Array.isArray(value) ? value.map(String) : [])
              }
            />
            <DataView
              value={{
                next_nodes: state.row.next_nodes,
                editable_fields: state.row.editable_fields,
                checkpoint_ref: state.row.checkpoint_ref,
              }}
            />
            {stream.approvals
              .filter((approval) => approval.status === "pending")
              .map((approval) => (
                <ApprovalCard key={text(approval.id)} approval={approval} />
              ))}
            {pending.map((question) => (
              <QuestionCard
                key={text(question.id)}
                question={question}
                run={run}
              />
            ))}
          </div>
        </div>
      )}
    </Localized>
  );
}
