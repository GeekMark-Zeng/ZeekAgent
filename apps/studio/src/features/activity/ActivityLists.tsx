import { useState } from "react";
import type { TrackedJob } from "../../../../../packages/client-core/job-registry";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, versionHeaders } from "../../../../../packages/client-core/records";
import { Badge, Button, Field, Glyph } from "../../../../../packages/design-system/ui";
import { ApprovalCard } from "../conversation/PendingDecisions";
import { DataView } from "../shared/DataView";
import { jobLabel } from "../../../../../packages/client-core/shared/job-label";
import { JobMonitor } from "../shared/JobMonitor";
import { LoadMore } from "../shared/LoadMore";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { SchemaSelect } from "../shared/SchemaSelect";
export function ApprovalList({
  filter,
  setFilter,
}: {
  filter: string;
  setFilter: (status: string) => void;
}) {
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
      {approvals.loaded && !approvals.error && !approvals.rows.length && (
        <p className="empty" role="status">
          <Glyph name="shield" size={28} />
          No approvals to review.
        </p>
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
  kind,
  tracked,
  scope,
  showAll,
}: {
  kind: "all" | "memory" | "index";
  tracked: TrackedJob[];
  scope?: string;
  showAll: () => void;
}) {
  const { api } = useClient();
  const t = useTranslation();
  const operation = kind === "index" ? "listMemoryIndexJobs" : "listMemoryJobs";
  const listing = useQuery(operation, {}, kind !== "all");
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState("");
  const [manual, setManual] = useState("");
  const [tracking, setTracking] = useState(false);
  const [lookupError, setLookupError] = useState("");
  async function trackJob() {
    const id = manual.trim();
    if (!id || tracking) return;
    setTracking(true);
    setLookupError("");
    try {
      await api.readFresh("getJob", { path: { job_id: id } });
      if (!api.jobs.snapshot().some(job => job.id === id)) {
        setLookupError("Unavailable");
        return;
      }
      showAll();
      setFilter("");
      setSelected(id);
      setManual("");
    } catch (error) {
      setLookupError(error instanceof Error ? error.message : "Unavailable");
    } finally {
      setTracking(false);
    }
  }
  const rows =
    kind === "all"
      ? tracked.map((job) => ({
          id: job.id,
          kind: job.kind,
          status: job.status,
        }))
      : listing.rows;
  const query = filter.trim().toLowerCase();
  const matches = query
    ? rows.filter((row) =>
        t(jobLabel(row.kind)).toLowerCase().includes(query) ||
        t(text(row.status)).toLowerCase().includes(query) ||
        JSON.stringify(row).toLowerCase().includes(query),
      )
    : rows;
  return (
    <Localized>
      {scope && (
        <div className="job-filter">
          <strong>{scope}</strong>
          <button type="button" className="text-button" onClick={showAll}>Show all jobs</button>
        </div>
      )}
      <div className="resource-toolbar">
        <div className="search-field">
          <Glyph name="search" />
          <input
            aria-label="Filter jobs"
            placeholder="Search jobs…"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
        </div>
        {kind === "all" && (
          <form
            className="job-tracking"
            onSubmit={(event) => {
              event.preventDefault();
              void trackJob();
            }}
          >
            <input
              aria-label="Job ID"
              placeholder="Track a job by ID"
              value={manual}
              disabled={tracking}
              onChange={(event) => {
                setManual(event.target.value);
                setLookupError("");
              }}
            />
            <Button type="submit" icon="plus" disabled={!manual.trim() || tracking}>
              Track job
            </Button>
          </form>
        )}
      </div>
      {lookupError && <p className="error-panel" role="alert">{lookupError}</p>}
      {listing.error && kind !== "all" && (
        <p className="error-panel">{listing.error.message}</p>
      )}
      {matches.map((job) => (
        <div className="activity-job" key={text(job.id)}>
          <button
            className="activity-job-heading"
            data-status={text(job.status)}
            aria-expanded={selected === job.id}
            onClick={() => setSelected(selected === job.id ? "" : text(job.id))}
          >
            <strong>{jobLabel(job.kind)}</strong>
            <span data-no-i18n>{text(job.id)}</span>
            <Badge>{text(job.status)}</Badge>
            <Glyph name={selected === job.id ? "caret" : "chevron"} size={14} />
          </button>
          {selected === job.id && <JobMonitor id={text(job.id)} />}
        </div>
      ))}
      {!matches.length && (kind === "all" || (listing.loaded && !listing.error)) && (
        <p className="empty" role="status">
          <Glyph name="activity" size={28} />
          {scope || query ? "No matching jobs." : "No jobs observed for this service yet."}
        </p>
      )}
      {kind !== "all" && <LoadMore operation={operation} data={listing.data} />}
    </Localized>
  );
}
