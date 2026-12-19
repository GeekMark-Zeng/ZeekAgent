import { useId, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Pager, PageMessage, useCoordinationPage } from "./CoordinationPage";
import { OriginalReport } from "./WorkspaceReports";

type RecentWorkProps = { workspaceId: string; match?: RecordValue };

function RecentResults({ workspaceId, match }: RecentWorkProps) {
  const t = useTranslation();
  const client = useClient();
  const { preferences } = usePreferences();
  const page = useCoordinationPage(
    "listHyperWorkspaceActivity",
    match ? { task_id: text(match.task_id) } : {},
    { workspace_id: workspaceId },
  );
  const [open, setOpen] = useState("");
  const rows = match
    ? page.rows.filter((row) =>
        ["task_id", "id", "kind", "version", "digest"].every(
          (field) => row[field] === match[field],
        ),
      )
    : page.rows;
  const format = new Intl.DateTimeFormat(preferences.language, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  function select(row: RecordValue) {
    if (row.kind === "report")
      return setOpen(open === row.id ? "" : text(row.id));
    client.selectWorkspace(workspaceId);
    client.selectSession(text(row.session_id), {
      kind: "message",
      id: text(row.id),
      version: number(row.version),
      digest: text(row.digest),
      runId: text(row.run_id),
      generation: number(row.generation),
    });
  }
  return (
    <>
      <PageMessage
        page={{ ...page, rows }}
        empty={
          match
            ? "The matched result is no longer available."
            : "No recent workspace results."
        }
      />
      <ul className="hyper-recent-list">
        {rows.map((row) => (
          <li key={text(row.id)}>
            <span data-no-i18n>{text(row.summary)}</span>
            <div>
              <time dateTime={text(row.occurred_at)}>
                {format.format(new Date(text(row.occurred_at)))}
              </time>
              <button
                type="button"
                className="text-button"
                aria-expanded={
                  row.kind === "report" ? open === row.id : undefined
                }
                onClick={() => select(row)}
              >
                {t(
                  row.kind === "report"
                    ? "Open workspace report"
                    : "Open final reply",
                )}
              </button>
            </div>
            {open === row.id && (
              <OriginalReport goal={text(row.objective_id)} source={row} />
            )}
          </li>
        ))}
      </ul>
      <Pager page={page} />
    </>
  );
}

export function WorkspaceRecentWork({ workspaceId, match }: RecentWorkProps) {
  const [open, setOpen] = useState(false);
  const id = useId(),
    t = useTranslation();
  return (
    <div className="hyper-recent">
      <button
        type="button"
        className="text-button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        {t(match ? "Matched recent result" : "Recent workspace results")}
      </button>
      <div id={id}>
        {open && <RecentResults workspaceId={workspaceId} match={match} />}
      </div>
    </div>
  );
}
