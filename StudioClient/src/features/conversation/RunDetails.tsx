import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  text,
  number,
  record,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Badge, Button } from "../../ui";
import { DataView } from "../shared/DataView";
import { OperationMenu } from "../shared/OperationMenu";
import { uploadFile } from "../../bridge/channel-client";
import { Localized } from "../../i18n";
import { AgentTasks } from "./AgentTasks";
export function RunDetails({
  session,
  run,
  tasks = [],
  taskError,
  onOpenAgent,
}: {
  session: RecordValue;
  run: RecordValue;
  tasks?: RecordValue[];
  taskError?: Error;
  onOpenAgent?: (id: string) => void;
}) {
  const { openAction, notice } = useClient();
  const id = text(run.id);
  const operations = useQuery(
    "listRunOperations",
    { path: { run_id: id } },
    !!id,
  );
  const artifacts = useQuery(
    "listRunArtifacts",
    { path: { run_id: id } },
    !!id,
  );
  const invocations = useQuery(
    "listInvocations",
    { path: { run_id: id } },
    !!id,
  );
  const unknown = operations.rows.filter((op) => op.status === "unknown");
  const resolve = async (operation: RecordValue) => {
    try {
      const response = await uploadFile("evidence", text(session.id));
      openAction({
        operation: "resolveOperation",
        options: {
          path: { operation_id: text(operation.id) },
          headers: versionHeaders(operation),
        },
        initial: {
          expected_version: operation.version,
          action_digest: operation.action_digest,
          outcome: "",
          evidence_artifact_ids: [record(response.data).id],
          note: "",
        },
      });
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <Localized>
      <div className="run-details">
        <div className="schema-heading">
          <h3>Execution details</h3>
          <OperationMenu
            groups={["Runs", "Operations", "Artifacts", "Processes", "Debug"]}
            scope={{
              run_id: id,
              session_id: text(session.id),
              turn_id: text(run.turn_id),
              development_id: text(run.development_id),
            }}
          />
        </div>
        <dl>
          <dt>Status</dt>
          <dd>
            <Badge>
              {run.awaiting_children
                ? "Waiting for subagents"
                : text(run.status)}
            </Badge>
          </dd>
          <dt>Run</dt>
          <dd>{id}</dd>
          <dt>Generation</dt>
          <dd>{number(run.generation)}</dd>
          <dt>Checkpoint</dt>
          <dd>{text(run.checkpoint_sync)}</dd>
          <dt>Model</dt>
          <dd>{text(session.model_ref, "Default")}</dd>
        </dl>
        <AgentTasks tasks={tasks} run={run} onOpenOutput={onOpenAgent} />
        {taskError && <p className="error-panel">{taskError.message}</p>}
        <h4>Recovery</h4>
        {unknown.map((operation) => (
          <div key={text(operation.id)} className="error-panel">
            <strong>Unknown effect</strong>
            <DataView value={operation.normalized_action} />
            <Button icon="upload" onClick={() => void resolve(operation)}>
              Attach evidence and reconcile
            </Button>
          </div>
        ))}
        <div className="actions">
          <Button
            icon="play"
            disabled={!id || unknown.length > 0 || !run.checkpoint_ref}
            onClick={() =>
              openAction({
                operation: "resumeRun",
                options: { path: { run_id: id }, headers: versionHeaders(run) },
                initial: {
                  expected_version: run.version,
                  expected_generation: run.generation,
                  action: "continue",
                  checkpoint_ref: run.checkpoint_ref,
                },
              })
            }
          >
            Resume run
          </Button>
          <Button
            icon="clock"
            onClick={() =>
              openAction({
                operation: "listCheckpoints",
                options: { path: { session_id: text(session.id) } },
              })
            }
          >
            Checkpoints & replay
          </Button>
        </div>
        <h4>Invocations</h4>
        {invocations.rows.map((invocation) => (
          <details key={text(invocation.id)}>
            <summary>
              {text(invocation.agent_name) || text(invocation.id)} ·{" "}
              {text(invocation.status)}
            </summary>
            <DataView value={invocation} />
            <Button
              icon="database"
              onClick={() =>
                openAction({
                  operation: "getInvocationContext",
                  options: { path: { invocation_id: text(invocation.id) } },
                })
              }
            >
              Inspect context
            </Button>
          </details>
        ))}
        <h4>Tools & artifacts</h4>
        {artifacts.rows.map((artifact) => (
          <details key={text(artifact.id)}>
            <summary>{text(artifact.filename) || text(artifact.id)}</summary>
            <DataView value={artifact} />
          </details>
        ))}
        <details>
          <summary>Frozen run state</summary>
          <DataView value={run} />
        </details>
      </div>
    </Localized>
  );
}
