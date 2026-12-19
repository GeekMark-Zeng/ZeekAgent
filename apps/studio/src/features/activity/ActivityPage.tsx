import { useEffect, useState, useSyncExternalStore } from "react";
import { SectionTitle, Tabs, Glyph } from "../../../../../packages/design-system/ui";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { isActiveJob } from "../../../../../packages/client-core/job-registry";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ApprovalList, GrantList, JobList } from "./ActivityLists";
import { RuntimeActivity } from "./RuntimeActivity";

function useRestoredJobStatus() {
  const { api, connected } = useClient();
  const generation = api.connectionGeneration;
  const [incomplete, setIncomplete] = useState(false);
  useEffect(() => {
    setIncomplete(false);
    if (!connected) return;
    const pending = api.jobs.snapshot().filter(api.jobs.needsRefresh);
    if (!pending.length) return;
    let disposed = false;
    const current = () => !disposed && generation === api.connectionGeneration;
    async function reconcile() {
      while (current()) {
        const job = pending.shift();
        if (!job) return;
        if (!api.jobs.needsRefresh(job)) continue;
        const options = { path: { job_id: job.id } };
        try {
          const fresh = api.readFresh("getJob", options);
          api.evictAfterRead("getJob", options);
          await fresh;
        } catch {
          if (current() && api.jobs.needsRefresh(job)) setIncomplete(true);
        }
      }
    }
    // Limit reads on reconnect and share any in-flight job monitor requests.
    for (let i = 0; i < 3; i++) void reconcile();
    return () => { disposed = true; };
  }, [api, connected, generation]);
  return incomplete;
}

export function ActivityPage() {
  const incomplete = useRestoredJobStatus();
  const [tab, setTab] = useState("Approvals");
  const [approvalStatus, setApprovalStatus] = useState("pending");
  const [jobScope, setJobScope] = useState<"Active jobs" | "Recovery required">();
  const { selectedSessionId, api } = useClient();
  const approvals = useQuery("listApprovals", { query: { status: "pending" } });
  const jobs = useSyncExternalStore(api.jobs.subscribe, api.jobs.snapshot);
  const byScope = {
    "Active jobs": jobs.filter(isActiveJob),
    "Recovery required": jobs.filter(({ status }) => status === "recovery_required"),
  };
  const chooseTab = (value: string) => {
    setTab(value);
    setJobScope(undefined);
    setApprovalStatus("pending");
  };
  return (
    <Localized>
      <section className="system-page activity-page">
        <SectionTitle
          title="Activity"
          actions={
            <OperationMenu
              groups={[
                "Approvals",
                "Operations",
                "Processes",
                "Jobs",
                "Events",
              ]}
              scope={{ session_id: selectedSessionId }}
            />
          }
        />
        <div className="activity-overview">
          <button
            type="button"
            aria-pressed={tab === "Approvals" && approvalStatus === "pending"}
            onClick={() => chooseTab("Approvals")}
          >
            <Glyph name="shield" />
            <strong>
              {approvals.loaded && !approvals.error
                ? `${approvals.rows.length}${approvals.row.next_cursor ? "+" : ""}`
                : "—"}
            </strong>{" "}
            <span>Pending approvals</span>
            <Glyph name="chevron" size={14} />
          </button>
          {(["Active jobs", "Recovery required"] as const).map((scope) => (
            <button
              key={scope}
              type="button"
              aria-pressed={jobScope === scope}
              onClick={() => {
                setTab("Jobs");
                setJobScope(jobScope === scope ? undefined : scope);
              }}
            >
              <Glyph name={scope === "Active jobs" ? "activity" : "warning"} />
              <strong>{byScope[scope].length}</strong>{" "}
              <span>{scope}</span>
              <Glyph name="chevron" size={14} />
            </button>
          ))}
        </div>
        {incomplete && <p role="status" className="activity-stale">Some jobs show their last known status.</p>}
        <Tabs
          items={[
            "Approvals",
            "Jobs",
            "Processes",
            "Recovery",
            "Grants",
            "Memory jobs",
            "Index jobs",
          ]}
          value={tab}
          onChange={chooseTab}
        />
        <div className="activity-content">
          {tab === "Approvals" ? (
            <ApprovalList filter={approvalStatus} setFilter={setApprovalStatus} />
          ) : tab === "Grants" ? (
            <GrantList />
          ) : tab === "Processes" ? (
            <RuntimeActivity />
          ) : tab === "Recovery" ? (
            <RuntimeActivity recovery />
          ) : (
            <JobList
              key={tab}
              tracked={jobScope ? byScope[jobScope] : jobs}
              scope={jobScope}
              showAll={() => setJobScope(undefined)}
              kind={
                tab === "Memory jobs"
                  ? "memory"
                  : tab === "Index jobs"
                    ? "index"
                    : "all"
              }
            />
          )}
        </div>
      </section>
    </Localized>
  );
}
