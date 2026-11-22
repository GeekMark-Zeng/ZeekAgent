import { useState, useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, versionHeaders } from "../../state/records";
import { Badge, Button, Field } from "../../ui";
import { ApprovalCard } from "../conversation/PendingDecisions";
import { DataView } from "../shared/DataView";
import { JobMonitor } from "../shared/JobMonitor";
import { LoadMore } from "../shared/LoadMore";
import { Localized } from "../../i18n";
import { SchemaSelect } from "../shared/SchemaSelect";
export function ApprovalList() {
  const [filter, setFilter] = useState("pending");
  const options = { query: filter ? { status: filter } : {} };
  const approvals = useQuery("listApprovals", options);
  return (
    <Localized>
      <Field label="Approval status">
        <SchemaSelect
          label="Approval status"
          value={filter}
          onChange={setFilter}
          options={[
            "pending",
            "approved",
            "rejected",
            "superseded",
            "expired",
            "",
          ].map((status) => ({
            value: status,
            label: status || "All approvals",
          }))}
        />
      </Field>
      {approvals.error && (
        <p className="error-panel">{approvals.error.message}</p>
      )}
      {approvals.rows.map((approval) =>
        approval.status === "pending" ? (
          <ApprovalCard key={text(approval.id)} approval={approval} />
        ) : (
          <details key={text(approval.id)}>
            <summary>
              {text(approval.id)} · {text(approval.status)}
            </summary>
            <DataView value={approval} />
          </details>
        ),
      )}
      {!approvals.loading && !approvals.rows.length && (
        <p className="empty">No approvals to review.</p>
      )}
      <LoadMore
        operation="listApprovals"
        options={options}
        data={approvals.data}
      />
    </Localized>
  );
}
export function GrantList() {
  const { openAction } = useClient();
  const grants = useQuery("listGrants");
  return (
    <>
      {grants.error && <p className="error-panel">{grants.error.message}</p>}
      {grants.rows.map((grant) => (
        <details key={text(grant.id)}>
          <summary>
            {text(grant.scope)} · {text(grant.scope_id)}
            <Badge>{grant.revoked_at ? "Revoked" : "Active"}</Badge>
          </summary>
          <DataView value={grant} />
          <Button
            danger
            icon="trash"
            disabled={!!grant.revoked_at}
            onClick={() =>
              openAction({
                operation: "revokeGrant",
                options: {
                  path: { grant_id: text(grant.id) },
                  headers: versionHeaders(grant),
                },
              })
            }
          >
            Revoke grant
          </Button>
        </details>
      ))}
      <LoadMore operation="listGrants" data={grants.data} />
    </>
  );
}
export function JobList({
  kind = "all",
}: {
  kind?: "all" | "memory" | "index";
}) {
  const { api } = useClient();
  const tracked = useSyncExternalStore(api.jobs.subscribe, api.jobs.snapshot);
  const operation = kind === "index" ? "listMemoryIndexJobs" : "listMemoryJobs";
  const listing = useQuery(operation, {}, kind !== "all");
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("");
  const [manual, setManual] = useState("");
  const rows =
    kind === "all"
      ? tracked.map((job) => ({
          id: job.id,
          kind: job.kind,
          status: job.status,
        }))
      : listing.rows;
  return (
    <Localized>
      <div className="resource-toolbar">
        <input
          aria-label="Filter jobs"
          placeholder="Search jobs…"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
        {kind === "all" && (
          <>
            <input
              aria-label="Job ID"
              placeholder="Track a job by ID"
              value={manual}
              onChange={(event) => setManual(event.target.value)}
            />
            <Button
              icon="plus"
              disabled={!manual.trim()}
              onClick={() => {
                api.jobs.observe({ job_id: manual.trim() });
                setSelected(manual.trim());
                setManual("");
              }}
            >
              Track job
            </Button>
          </>
        )}
      </div>
      {listing.error && kind !== "all" && (
        <p className="error-panel">{listing.error.message}</p>
      )}
      {rows
        .filter((row) =>
          JSON.stringify(row).toLowerCase().includes(filter.toLowerCase()),
        )
        .map((job) => (
          <div className="activity-job" key={text(job.id)}>
            <button
              className="activity-job-heading"
              onClick={() =>
                setSelected(selected === job.id ? "" : text(job.id))
              }
            >
              <strong>{job.kind === "hyper_experience" ? "Coordination experience extraction" :
                text(job.kind, "Background job")}</strong>
              <span data-no-i18n>{text(job.id)}</span>
              <Badge>{text(job.status)}</Badge>
            </button>
            {selected === job.id && <JobMonitor id={text(job.id)} />}
          </div>
        ))}
      {!rows.length && (
        <p className="empty">No jobs observed for this service yet.</p>
      )}
      {kind !== "all" && <LoadMore operation={operation} data={listing.data} />}
    </Localized>
  );
}
