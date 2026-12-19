import { useEffect, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { QueryError } from "./QueryError";
import { activityAppearance, activityLabels } from "./work-item-activity";

type Filter = (activity: string) => void;

function ActivityTotals({ counts, filter }: { counts: RecordValue; filter: Filter }) {
  const t = useTranslation();
  return Object.entries(counts).map(([activity, value]) => {
    const count = number(value);
    const label = t(activityLabels[activity] ?? activity);
    return (
      <button type="button" key={activity} data-tone={activityAppearance(activity).tone}
        aria-label={`${label} (${count})`} onClick={() => filter(activity)}>
        <b>{count}</b> {label}
      </button>
    );
  });
}

function ObjectiveCounts({ goal, filter }: { goal: string; filter: Filter }) {
  const { api } = useClient();
  const t = useTranslation();
  const { preferences } = usePreferences();
  const options = { path: { objective_id: goal } };
  const summary = useQuery("getHyperObjectiveProgress", options);
  useEffect(() => () => api.evict("getHyperObjectiveProgress", { path: { objective_id: goal } }), [api, goal]);
  if (summary.error) return <QueryError message={summary.error.message} retry={summary.reload} />;
  if (!summary.loaded) return <small role="status">{t("Loading…")}</small>;
  const instant = text(summary.row.captured_at);
  return (
    <div className="hyper-queue-counts" role="group" aria-label={t("All work item counts")}>
      <ActivityTotals counts={record(summary.row.activities)} filter={filter} />
      <div className="hyper-count-time">
        <time dateTime={instant}>{t("Counted at {time}").replace("{time}",
          new Date(instant).toLocaleTimeString(preferences.language, { hourCycle: "h23" }))}</time>
        <IconButton icon="refresh" label="Refresh counts" disabled={summary.loading}
          onClick={() => void summary.reload().catch(() => {})} />
      </div>
    </div>
  );
}

export function QueueCounts({ rows, complete, goal, filter }: {
  rows: RecordValue[]; complete: boolean; goal: string; filter: Filter;
}) {
  const t = useTranslation();
  const [showAll, setShowAll] = useState(false);
  const counts: Record<string, number> = {};
  for (const row of rows) {
    const state = text(row.activity) || text(row.state);
    counts[state] = (counts[state] ?? 0) + 1;
  }
  return (
    <>
      {(!showAll || complete) && <div className="hyper-queue-counts" role="group"
        aria-label={t(complete ? "Work item counts" : "Counts on this page")}>
        {!complete && <small>{t("On this page")}</small>}
        <ActivityTotals counts={counts} filter={filter} />
      </div>}
      {showAll && !complete && <ObjectiveCounts goal={goal} filter={filter} />}
      {!complete && <button type="button" className="text-button hyper-count-scope" aria-expanded={showAll}
        onClick={() => setShowAll(!showAll)}>{t(showAll ? "Show page counts" : "Count all work items")}</button>}
    </>
  );
}
