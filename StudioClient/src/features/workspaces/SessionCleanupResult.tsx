import { Localized } from "../../i18n";
import type { RecordValue } from "../../state/records";

export function SessionCleanupResult({ result }: { result: RecordValue }) {
  const counts = [
    ["deleted_messages", "Messages removed"],
    ["retained_shared_messages", "Shared messages retained"],
    ["deleted_artifacts", "Artifacts removed"],
    ["deleted_snapshots", "Snapshots removed"],
    ["deleted_blobs", "Stored blobs removed"],
    ["deleted_working_copies", "File tracking records removed"],
  ];
  return (
    <Localized>
      <section>
        <h3>Cleanup complete</h3>
        <dl className="cleanup-counts">
          {counts.map(([key, label]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>{typeof result[key] === "number" ? result[key] : "—"}</dd>
            </div>
          ))}
        </dl>
      </section>
    </Localized>
  );
}
