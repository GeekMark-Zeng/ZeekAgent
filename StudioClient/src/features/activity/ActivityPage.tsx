import { useState } from "react";
import { SectionTitle, Tabs } from "../../ui";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { Localized } from "../../i18n";
import type { OperationId } from "../../contracts/operation-types";
export function ActivityPage() {
  const [tab, setTab] = useState("Approvals");
  const { selectedSessionId } = useClient();
  const operation: OperationId =
    tab === "Grants"
      ? "listGrants"
      : tab === "Memory jobs"
        ? "listMemoryJobs"
        : tab === "Index jobs"
          ? "listMemoryIndexJobs"
          : "listApprovals";
  const query = useQuery(operation);
  return (
    <Localized>
      <section className="activity-page">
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
        <Tabs
          items={["Approvals", "Grants", "Memory jobs", "Index jobs"]}
          value={tab}
          onChange={setTab}
        />
        <DataView value={query.data} />
      </section>
    </Localized>
  );
}
