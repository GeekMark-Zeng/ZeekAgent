import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { uploadFile } from "../../bridge/channel-client";
import { Button } from "../../ui";
import { Localized } from "../../i18n";
import { DataView } from "../shared/DataView";

// Mount only for recovery_required runs; ordinary conversations need no recovery queries.
export function RunRecoveryNotice({
  session,
  run,
}: {
  session: RecordValue;
  run: RecordValue;
}) {
  const { api, openAction, notice } = useClient();
  const operations = useQuery(
    "listRunOperations",
    { path: { run_id: text(run.id) } },
    !!run.id,
  );
  const unknown = operations.rows.filter(
    (operation) => operation.status === "unknown",
  );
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
      <section className="error-panel" role="alert">
        <strong>Recovery required</strong>
        <p>Reconcile unknown effects before resuming this run.</p>
        {operations.error && <p>{operations.error.message}</p>}
        {unknown.map((operation) => (
          <div key={text(operation.id)}>
            <strong>Unknown effect</strong>
            <DataView value={operation.normalized_action} />
            <Button icon="upload" onClick={() => void resolve(operation)}>
              Attach evidence and reconcile
            </Button>
          </div>
        ))}
        <Button
          icon="play"
          disabled={
            !operations.loaded ||
            !!operations.error ||
            !!operations.row.next_cursor ||
            unknown.length > 0 ||
            !run.checkpoint_ref ||
            run.checkpoint_sync !== "confirmed"
          }
          onClick={() =>
            openAction({
              operation: "resumeRun",
              options: {
                path: { run_id: text(run.id) },
                headers: versionHeaders(run),
              },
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
        {!!operations.row.next_cursor && (
          <Button
            onClick={() =>
              void api
                .list("listRunOperations", { path: { run_id: text(run.id) } })
                .then((items) =>
                  api.set(
                    "listRunOperations",
                    { path: { run_id: text(run.id) } },
                    { ...operations.row, items, next_cursor: null },
                  ),
                )
                .catch((error) => notice(error.message))
            }
          >
            Load more
          </Button>
        )}
        {operations.error && (
          <Button
            onClick={() =>
              openAction({
                operation: "listRunOperations",
                options: { path: { run_id: text(run.id) } },
              })
            }
          >
            Review evidence
          </Button>
        )}
      </section>
    </Localized>
  );
}
