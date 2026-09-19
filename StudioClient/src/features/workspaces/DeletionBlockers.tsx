import type { OperationId } from "../../contracts/operation-types";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../state/records";
import { Localized } from "../../i18n";
import { Badge, IconButton } from "../../ui";

export function DeletionBlockers({ rows }: { rows: RecordValue[] }) {
  const { openAction } = useClient();
  const readers: Record<string, [OperationId, string]> = {
    run: ["getRun", "run_id"],
    job: ["getJob", "job_id"],
    operation: ["getOperation", "operation_id"],
    processes: ["getProcess", "process_id"],
  };
  if (!rows.length) return null;
  return (
    <Localized>
      <div className="deletion-blockers">
        <h3>Blocking resources</h3>
        <p className="muted small">
          Finish active work and reconcile uncertain effects, then refresh and
          review the deletion.
        </p>
        {rows.map((row) => {
          const reader = readers[text(row.kind)];
          return (
            <div className="lifecycle-row" key={`${row.kind}:${row.id}`}>
              <span>
                <small>{text(row.kind)}</small>
                <strong data-no-i18n>{text(row.id)}</strong>
              </span>
              <Badge>{text(row.status)}</Badge>
              {reader && (
                <IconButton
                  icon="search"
                  label="Inspect blocking resource"
                  onClick={() =>
                    openAction({
                      operation: reader[0],
                      options: { path: { [reader[1]]: text(row.id) } },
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
