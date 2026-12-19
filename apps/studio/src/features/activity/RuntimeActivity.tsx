import { useState } from "react";
import { useClient } from "../../state/client-context";
import { useCurrentSession, useQuery } from "../../state/queries";
import { text, versionHeaders } from "../../../../../packages/client-core/records";
import { Button, Field } from "../../../../../packages/design-system/ui";
import { DataView } from "../shared/DataView";
import { LoadMore } from "../shared/LoadMore";
import { OperationResolution } from "../shared/ResourceDecisions";
import { Localized } from "../../../../../packages/design-system/i18n";
export function RuntimeActivity({ recovery = false }: { recovery?: boolean }) {
  const { openAction } = useClient();
  const session = useCurrentSession();
  const [selected, setSelected] = useState("");
  const id = selected || text(session.row.active_run_id);
  const run = useQuery("getRun", { path: { run_id: id } }, !!id);
  const operation = recovery ? "listRunOperations" : "listRunProcesses";
  const options = { path: { run_id: id } };
  const query = useQuery(operation, options, !!id);
  const unknown = query.rows.filter(
    (operation) => operation.status === "unknown",
  );
  return (
    <Localized>
      <Field label="Run">
        <input
          placeholder="Current session run or a Run ID"
          value={id}
          onChange={(event) => setSelected(event.target.value)}
        />
      </Field>
      {query.error && <p className="error-panel">{query.error.message}</p>}
      {recovery ? (
        <>
          {unknown.map((operation) => (
            <OperationResolution
              key={text(operation.id)}
              operation={operation}
              sessionId={text(run.row.session_id)}
            />
          ))}
          <Button
            primary
            icon="play"
            disabled={
              !id ||
              !query.loaded ||
              !!query.row.next_cursor ||
              unknown.length > 0 ||
              !run.row.checkpoint_ref ||
              !["paused", "recovery_required"].includes(text(run.row.status))
            }
            onClick={() =>
              openAction({
                operation: "resumeRun",
                options: {
                  path: { run_id: id },
                  headers: versionHeaders(run.row),
                },
                initial: {
                  expected_version: run.row.version,
                  expected_generation: run.row.generation,
                  checkpoint_ref: run.row.checkpoint_ref,
                  action: "continue",
                },
              })
            }
          >
            Resume after review
          </Button>
          <details>
            <summary>All execution operations</summary>
            <DataView value={query.data} />
          </details>
        </>
      ) : (
        query.rows.map((process) => (
          <details key={text(process.id)}>
            <summary>
              {text(process.id)} · {text(process.status)}
            </summary>
            <DataView value={process} />
            <Button
              icon="stop"
              disabled={!["starting", "running"].includes(text(process.status))}
              onClick={() =>
                openAction({
                  operation: "stopProcess",
                  options: {
                    path: { process_id: text(process.id) },
                    headers: versionHeaders(process),
                  },
                  initial: {
                    expected_version: process.version,
                    expected_generation: process.generation ?? null,
                    reason: "Stopped from Studio",
                  },
                })
              }
            >
              Stop process
            </Button>
          </details>
        ))
      )}
      <LoadMore operation={operation} options={options} data={query.data} />
    </Localized>
  );
}
