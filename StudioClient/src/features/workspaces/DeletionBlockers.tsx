import type { OperationId } from "../../contracts/operation-types";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Localized } from "../../i18n";
import { Badge, IconButton } from "../../ui";

const kinds: Record<string, string> = {
  run: "Run",
  job: "Background job",
  operation: "Operation",
  development: "Development task",
  agent_task: "Agent task",
  processes: "Process",
  mcp_connections: "MCP connection",
};
const reasons: Record<string, string> = {
  queued: "Queued",
  active: "Active",
  running: "Running",
  cancelling: "Stopping",
  unknown: "Unknown result",
  recovery_required: "Needs reconciliation",
  active_lease: "Active file lease",
  active_worker: "Worker not released",
  reserved_files: "Reserved files",
  starting: "Starting",
  stopping: "Stopping",
  waiting_approval: "Waiting for approval",
  waiting_input: "Waiting for input",
};

export function DeletionBlockers({ rows }: { rows: RecordValue[] }) {
  const { openAction } = useClient();
  const readers: Record<string, [OperationId, string]> = {
    run: ["getRun", "run_id"],
    job: ["getJob", "job_id"],
    operation: ["getOperation", "operation_id"],
    processes: ["getProcess", "process_id"],
  };
  if (!rows.length) return null;
  const grouped = new Map<
    string,
    { kind: string; id: string; statuses: Set<string> }
  >();
  for (const row of rows) {
    const kind = text(row.kind),
      id = text(row.id),
      key = `${kind}:${id}`;
    const item = grouped.get(key) ?? { kind, id, statuses: new Set<string>() };
    item.statuses.add(text(row.status));
    grouped.set(key, item);
  }
  return (
    <Localized>
      <div className="deletion-blockers">
        <h3>Blocking resources</h3>
        <p className="muted small">
          Finish active work and reconcile uncertain effects, then refresh and
          review the deletion.
        </p>
        {[...grouped.values()].map((row) => {
          const reader = readers[row.kind];
          return (
            <div className="lifecycle-row" key={`${row.kind}:${row.id}`}>
              <span>
                <small>{kinds[row.kind] ?? row.kind}</small>
                <strong data-no-i18n>{row.id}</strong>
              </span>
              <div className="deletion-blocker-reasons">
                {[...row.statuses].map((status) => (
                  <Badge key={status}>{reasons[status] ?? status}</Badge>
                ))}
              </div>
              {reader && (
                <IconButton
                  icon="search"
                  label="Inspect blocking resource"
                  onClick={() =>
                    openAction({
                      operation: reader[0],
                      options: { path: { [reader[1]]: row.id } },
                    })
                  }
                />
              )}
            </div>
          );
        })}
      </div>
    </Localized>
  );
}
