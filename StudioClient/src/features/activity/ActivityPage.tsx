import { useState, useSyncExternalStore } from "react";
import { SectionTitle, Tabs, Glyph } from "../../ui";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized } from "../../i18n";
import { ApprovalList, GrantList, JobList } from "./ActivityLists";
import { RuntimeActivity } from "./RuntimeActivity";
export function ActivityPage() {
  const [tab, setTab] = useState("Approvals");
  const { selectedSessionId, api } = useClient();
  const approvals = useQuery("listApprovals", { query: { status: "pending" } });
  const jobs = useSyncExternalStore(api.jobs.subscribe, api.jobs.snapshot);
  return (
    <Localized>
      <section className="system-page activity-page">
        <SectionTitle
          eyebrow="IN THE BACKGROUND"
          title="Activity"
          description="Keep an eye on everything your agents are doing."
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
          <div>
            <Glyph name="shield" />
            <strong>
              {approvals.rows.length}
              {approvals.row.next_cursor ? "+" : ""}
            </strong>
            <span>Pending approvals</span>
          </div>
          <div>
            <Glyph name="activity" />
            <strong>
              {
                jobs.filter((job) =>
                  ["queued", "running", "waiting_approval"].includes(
                    job.status,
                  ),
                ).length
              }
            </strong>
            <span>Active jobs</span>
          </div>
          <div>
            <Glyph name="warning" />
            <strong>
              {jobs.filter((job) => job.status === "recovery_required").length}
            </strong>
            <span>Recovery required</span>
          </div>
        </div>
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
          onChange={setTab}
        />
        <div className="activity-content">
          {tab === "Approvals" ? (
            <ApprovalList />
          ) : tab === "Grants" ? (
            <GrantList />
          ) : tab === "Processes" ? (
            <RuntimeActivity />
          ) : tab === "Recovery" ? (
            <RuntimeActivity recovery />
          ) : (
            <JobList
              key={tab}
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
