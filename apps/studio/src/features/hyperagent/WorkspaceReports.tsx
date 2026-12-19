import { useContext, useId, useState } from "react";
import { AssignmentNavigation } from "./assignment-navigation";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { CoordinationBasis } from "./CoordinationContext";
import { WorkItemLink } from "./WorkItemLink";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { activityLabels } from "./work-item-activity";
import { briefWorkspaceSummary } from "./WorkspaceSummary";

const deliveryReasons: Record<string, string> = {
  awaiting_assignment: "Waiting for the first assignment",
  execution_reference_unavailable: "The referenced result or execution changed",
  ambiguous_session_task: "The referenced result or execution changed",
  waiting_input: "Waiting for input",
  waiting_approval: "Waiting for approval",
  recovery_required: "Recovery required",
  recovery_review_required: "Recovery required",
  required_source_route_denied: "The source does not authorize this model route.",
  source_dispatch_not_authorized: "The original permission record needs review.",
  paused: "Execution paused",
};

const deliveryStates: Record<string, string> = {
  delivered: "Workspace received", held: "On hold", superseded: "Superseded",
  pending: "Awaiting workspace delivery", cancelled: "Cancelled",
};

export function AddressedDeliveries({ goal, rows, compact = false }: {
  goal: string; rows: RecordValue[]; compact?: boolean;
}) {
  const t = useTranslation();
  const { selectWorkspace, selectSession } = useClient();
  const [open, setOpen] = useState(false);
  const received = rows.filter(row => row.state === "delivered").length;
  return <>
    {compact && <button type="button" className="text-button hyper-reply-link" aria-expanded={open}
      onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={13} />
      {t("Workspace received")} · {received} / {rows.length}
    </button>}
    {(!compact || open) && <ul className="hyper-input-deliveries">
      {rows.map(row => <li key={text(row.work_item_id)}>
        <button type="button" className="text-button" disabled={!row.session_id} onClick={() => {
          selectWorkspace(text(row.workspace_id));
          selectSession(text(row.session_id));
        }}>
          <Glyph name="chat" size={13} />
          <span data-no-i18n>{text(row.workspace_name)}</span>
          <span data-no-i18n>{briefWorkspaceSummary(row.outcome)}</span>
        </button>
        <small>{t(deliveryReasons[text(row.reason)] || deliveryStates[text(row.state)] || text(row.state))}</small>
        {!!row.continue_from && <ResultSourceLink goal={goal} source={record(row.continue_from)} />}
      </li>)}
    </ul>}
  </>;
}

const reasons: Record<string, string> = {
  coordination_memory_changed: "A coordination preference changed while the model was working.",
  no_workspace_reports: "There are no workspace reports to analyze.",
  objective_not_active: "Analysis requires an active objective.",
  coordination_interrupted: "The analysis was interrupted.",
  coordinator_unavailable: "Coordinator model unavailable",
  coordinator_binding_changed: "The coordinator model changed.",
  required_source_route_denied:
    "The source does not authorize this model route.",
  invalid_report_citation: "The answer cited an unknown report.",
  missing_decision_source: "The answer omitted a pending workspace decision.",
  recovery_review_required: "Recovery review required",
  report_sources_changed: "The underlying reports have changed.",
  invalid_acceptance_assignment: "The proposed owner does not match the original outcome or its participants.",
  assignment_scope_changed: "The work item or its responsibilities changed during the review.",
  dependency_scope_changed: "The file designation or work item changed during the review.",
  invalid_dependency_change: "The report does not support this dependency change.",
  dependency_cycle: "The proposed dependencies would make work items wait for each other.",
  duplicate_dependency: "This dependency already exists.",
  source_receiver_mismatch: "The quoted request names a different workspace. Review its recipient.",
};

function ReportTime({ instant }: { instant: string }) {
  const { preferences } = usePreferences();
  if (!instant) return null;
  return (
    <time dateTime={instant}>
      {new Intl.DateTimeFormat(preferences.language, {
        dateStyle: "medium",
        timeStyle: "medium",
        hourCycle: "h23",
      }).format(new Date(instant))}
    </time>
  );
}

function StoredAnalysis({ goal, review }: { goal: string; review: string }) {
  const result = useQuery("getHyperReportReview", {
    path: { objective_id: goal, review_id: review },
  });
  const t = useTranslation();
  if (result.error) return <p role="alert">{result.error.message}</p>;
  if (!result.loaded) return <p role="status">{t("Loading…")}</p>;
  return <InquiryResponse goal={goal} inquiry={result.row} />;
}

function ReportBody({
  goal,
  row,
  analysis,
  passage,
}: {
  goal: string;
  row: RecordValue;
  analysis: "open" | "toggle" | "omit";
  passage?: readonly [number, number];
}) {
  const t = useTranslation();
  const client = useClient();
  const [analysisOpen, setAnalysisOpen] = useState(false);
  const summary = text(row.summary);
  const points = passage && Array.from(summary);
  return (
    <div className="hyper-report-body">
      <p data-no-i18n>{passage && points && passage[0] >= 0 &&
        passage[0] < passage[1] && passage[1] <= points.length ? <>
          {points.slice(0, passage[0]).join("")}<mark>{points.slice(...passage).join("")}</mark>
          {points.slice(passage[1]).join("")}
        </> : summary}</p>
      {!!row.workspace_purpose && <p><strong>{t("Reported workspace purpose")}</strong>{" · "}
        <span data-no-i18n>{text(row.workspace_purpose)}</span></p>}
      <button
        type="button"
        className="text-button"
        onClick={() => {
          client.selectWorkspace(text(row.workspace_id));
          client.selectSession(text(row.session_id));
        }}
      >
        <Glyph name="chat" size={13} /> {t("Open session")}
      </button>
      {!!row.review_id && analysis === "toggle" && (
        <button
          className="text-button"
          type="button"
          aria-expanded={analysisOpen}
          onClick={() => setAnalysisOpen(!analysisOpen)}
        >
          <Glyph name={analysisOpen ? "caret" : "chevron"} size={12} />
          {t("Show report analysis")}
        </button>
      )}
      {(analysis === "open" || analysisOpen) && !!row.review_id && (
        <StoredAnalysis goal={goal} review={text(row.review_id)} />
      )}
    </div>
  );
}

export function OriginalReport({
  goal,
  source,
  showReview = false,
  goalTitle,
  passage,
}: {
  goal: string;
  source: RecordValue;
  showReview?: boolean;
  goalTitle?: string;
  passage?: readonly [number, number];
}) {
  const t = useTranslation();
  const query = useQuery("listHyperTaskReports", {
    path: { task_id: text(source.task_id) },
    query: { objective_id: goal, report_id: text(source.id) },
  });
  if (query.error) return <p role="alert">{query.error.message}</p>;
  if (!query.loaded) return <p role="status">{t("Loading…")}</p>;
  const row = query.rows.find(
    (item) =>
      item.id === source.id &&
      item.version === source.version &&
      item.digest === source.digest &&
      item.run_id === source.run_id &&
      item.generation === source.generation,
  );
  return row ? (
    <>
      {goalTitle && <header className="hyper-report-origin">
        <h3 data-no-i18n>{text(row.workspace_name)}</h3>
        <p data-no-i18n>{goalTitle}</p>
      </header>}
      <ReportBody goal={goal} row={row} analysis={showReview ? "open" : "omit"} passage={passage} />
    </>
  ) : (
    <p>{t("Source unavailable")}</p>
  );
}

export function ResultSourceLink({
  goal,
  source,
  index,
  onContinue,
  originalReport = false,
  showWorkspace = false,
}: {
  goal: string;
  source: RecordValue;
  index?: number;
  onContinue?: (source: RecordValue) => void;
  originalReport?: boolean;
  showWorkspace?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const client = useClient();
  const t = useTranslation();
  const delivery = source.kind === "delivery";
  return (
    <>
      <button
        className="text-button"
        type="button"
        aria-expanded={delivery ? undefined : open}
        onClick={() => {
          if (!delivery) return setOpen(!open);
          client.selectWorkspace(text(source.workspace_id));
          client.selectSession(text(source.session_id), {
            kind: "message",
            id: text(source.id),
            version: number(source.version),
            digest: text(source.digest),
            runId: text(source.run_id),
            generation: number(source.generation),
          });
        }}
      >
        <Glyph
          name={delivery ? "chat" : open ? "caret" : "chevron"}
          size={13}
        />
        {originalReport && <>{t("Source report")}{" "}</>}
        {index === undefined && !originalReport && !showWorkspace ? t(open ? "Close referenced result" : "Open referenced result") : (
          <>
            <span data-no-i18n>{index !== undefined ? `[${index}] ` : ""}{text(source.workspace_name)}</span>
            {delivery && t("Open final reply")}
          </>
        )}
      </button>
      {open && <OriginalReport goal={goal} source={source} />}
      {(open || delivery) && onContinue && (
        <button type="button" className="text-button" onClick={() => onContinue(source)}>
          <Glyph name="chat" size={13} />{t("Continue from this result")}
        </button>
      )}
    </>
  );
}

export function InquiryResponse({
  goal,
  inquiry,
  onContinue,
  conversation = false,
  live = false,
}: {
  goal: string;
  inquiry: RecordValue;
  onContinue?: (source: RecordValue) => void;
  conversation?: boolean;
  live?: boolean;
}) {
  const t = useTranslation();
  const snapshot = record(inquiry.snapshot);
  const analysis = record(inquiry.analysis);
  const refs = records(inquiry.sources);
  const assignments = records(inquiry.assignments);
  const dependencies = records(inquiry.dependency_changes);
  const changeSources = new Set(dependencies.map((change) => change.source_report_id));
  const citations = Array.isArray(analysis.source_numbers)
    ? analysis.source_numbers.map((value) => number(value)).filter((n) => refs[n - 1] && !changeSources.has(refs[n - 1].id))
    : [];
  const historicalAssignment = assignments.length > 0 && inquiry.reason === "report_sources_changed";
  const [expandedOwner, setExpandedOwner] = useState("");
  const status = text(inquiry.status);
  const progress = inquiry.kind === "status";
  const navigation = useContext(AssignmentNavigation);
  const highlights = records(snapshot.highlights);
  const title = t(progress ? "Recorded progress" : "Workspace report analysis");
  return (
    <section className="hyper-plan hyper-inquiry" aria-label={title}>
      <header>
        <Glyph name="hyperAgent" size={16} />
        <strong>{title}</strong>
        {!conversation && (progress ? (
          <ReportTime instant={text(snapshot.captured_at)} />
        ) : (
          <span data-no-i18n>{text(inquiry.model_ref)}</span>
        ))}
      </header>
      {progress ? (
        <>
          <p>
            {t(
              snapshot.review_required
                ? "Recovery review required"
                : snapshot.closure === "completed"
                  ? "Objective delivered"
                  : snapshot.intent === "stopped"
                    ? "Stopped"
                    : snapshot.intent === "paused"
                      ? "Paused"
                      : "Objective open",
            )}
          </p>
          {highlights.length > 0 && <ul className="hyper-progress-highlights">
            {highlights.map(item => <li key={text(item.task_id)}>
              <small>
                {text(item.workspace_name)} · {t(activityLabels[text(item.activity)] || "Source unavailable")}
              </small>
              {navigation ? <button type="button" className="text-button" onClick={() => navigation.open({
                id: text(item.task_id), workspace: text(item.workspace_name), outcome: text(item.outcome),
              })}><span data-no-i18n>{text(item.outcome)}</span><Glyph name="right" size={12} /></button>
                : <span data-no-i18n>{text(item.outcome)}</span>}
            </li>)}
          </ul>}
          {snapshot.delivery_id && typeof snapshot.verified_count === "number" &&
            <p>{t("{count} verified outcomes").replace("{count}", String(snapshot.verified_count))}</p>}
          {navigation && !!snapshot.delivery_id && !!snapshot.delivery_revision &&
            <button className="text-button" type="button" onClick={() =>
              navigation.delivery(text(snapshot.delivery_id), number(snapshot.delivery_revision))}>
              {t("View recorded delivery")} <Glyph name="right" size={12} /></button>}
          <dl>
            {Object.entries(record(snapshot.activities)).map(
              ([state, count]) => (
                <div key={state}>
                  <dt>{t(activityLabels[state] || state)}</dt>
                  <dd>{number(count)}</dd>
                </div>
              ),
            )}
            {number(snapshot.unassigned_required) > 0 && (
              <div>
                <dt>{t("Unassigned requirements")}</dt>
                <dd>{number(snapshot.unassigned_required)}</dd>
              </div>
            )}
          </dl>
        </>
      ) : status === "answered" ? (
        <>
          <p data-no-i18n>{text(analysis.summary)}</p>
          {Array.isArray(analysis.next_steps) &&
            analysis.next_steps.length > 0 && (
              <>
                <strong>{t("Suggested next steps")}</strong>
                <ul>
                  {analysis.next_steps.map((step, i) => (
                    <li key={i} data-no-i18n>
                      {text(step)}
                    </li>
                  ))}
                </ul>
              </>
            )}
          {citations.length > 0 && <ul className="hyper-report-sources">
            {citations.map((n) => {
                const source = refs[n - 1];
                return (
                  <li key={text(source.id)}>
                    <ResultSourceLink goal={goal} index={n} source={source} onContinue={onContinue} />
                  </li>
                );
              })}
          </ul>}
        </>
      ) : live && !progress && (status === "queued" || status === "running") ? (
        <ActivityStatus running icon={status === "running" ? "activity" : "clock"}
          label={t(status === "running" ? "Analyzing workspace reports" : "Waiting for analysis")} />
      ) : (
        <p role="status">
          {t(
            status === "queued"
              ? "Waiting for analysis"
              : status === "running"
                ? "Analyzing workspace reports"
                : historicalAssignment
                  ? "The responsibility change below was recorded before the analysis sources changed."
                  : dependencies.length && inquiry.reason === "report_sources_changed"
                    ? "These dependencies changed before the underlying reports were updated."
                  : reasons[text(inquiry.reason)] || "Report analysis unavailable",
          )}
        </p>
      )}
      {!progress && !!inquiry.id && (
        <CoordinationBasis goal={goal} decision={text(inquiry.id)} fallback={inquiry.fallback} />
      )}
      {dependencies.length > 0 && (
        <section className="hyper-assigned-outcomes">
          <strong>{t("Updated dependencies")}</strong>
          <ul className="hyper-requirement-list">
            {dependencies.map((item) => {
              const edge = text(item.edge_id);
              const source = refs.findIndex((ref) => ref.id === item.source_report_id);
              const report = source >= 0 ? refs[source] : record(item.source_report);
              return (
                <li key={edge}>
                  <p data-no-i18n>{text(item.required_result)}</p>
                  {([
                    ["previous_supplier", "Previous supplier"],
                    ["supplier", "File supplier"],
                    ["recipient", "File recipient"],
                  ] as const).map(([field, role]) => {
                    const task = record(item[field]);
                    if (!task.task_id) return null;
                    const key = edge + field;
                    return <WorkItemLink key={key} goal={goal} task={text(task.task_id)} role={role}
                      label={[text(task.workspace_name), text(task.outcome)].filter(Boolean).join(" · ")}
                      open={expandedOwner === key}
                      onToggle={() => setExpandedOwner(expandedOwner === key ? "" : key)} />;
                  })}
                  {!!report.id && <ResultSourceLink goal={goal} index={source >= 0 ? source + 1 : undefined}
                    source={report} originalReport onContinue={onContinue} />}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {assignments.length > 0 && (
        <section className="hyper-assigned-outcomes">
          <strong>
            {t(assignments.some((item) => item.previous_owner) ? "Acceptance responsibilities" : "Acceptance assigned")}
          </strong>
          <ul className="hyper-requirement-list">
            {assignments.map((item) => {
              const previous = record(item.previous_owner);
              const id = text(item.requirement_id);
              const formerKey = id + ":previous";
              return (
                <li key={id}>
                  <p data-no-i18n>{text(item.text)}</p>
                  {!!previous.task_id && (
                    <WorkItemLink goal={goal} task={text(previous.task_id)} role="Previous owner"
                      label={[text(previous.workspace_name), text(previous.outcome)].filter(Boolean).join(" · ")}
                      open={expandedOwner === formerKey}
                      onToggle={() => setExpandedOwner(expandedOwner === formerKey ? "" : formerKey)} />
                  )}
                  <WorkItemLink goal={goal} task={text(item.owner_task_id)}
                    role={previous.task_id ? "Receiving owner" : undefined}
                    open={expandedOwner === id}
                    onToggle={() => setExpandedOwner(expandedOwner === id ? "" : id)}
                    label={[text(item.owner_workspace_name), text(item.owner_outcome)].filter(Boolean).join(" · ")} />
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </section>
  );
}

function ReportList({ task }: { task: RecordValue }) {
  const t = useTranslation();
  const goal = text(task.objective_id);
  const page = useCoordinationPage(
    "listHyperTaskReports",
    { objective_id: goal },
    { task_id: text(task.id) },
  );
  const kinds: Record<string, string> = {
    progress: "Progress report",
    result: "Workspace result",
    needs_decision: "Decision requested",
  };
  return (
    <>
      <PageMessage page={page} empty="No workspace reports." />
      <ol className="hyper-instruction-list">
        {page.rows.map((row) => (
          <li key={text(row.id)}>
            <strong>{t(kinds[text(row.kind)])}</strong>{" "}
            <ReportTime instant={text(row.created_at)} />
            <ReportBody goal={goal} row={row} analysis="toggle" />
          </li>
        ))}
      </ol>
      <Pager page={page} />
    </>
  );
}

export function TaskReports({ task }: { task: RecordValue }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const t = useTranslation();
  return (
    <section className="hyper-joint-history">
      <button
        type="button"
        className="text-button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />{" "}
        {t("Workspace reports")}
      </button>
      <div id={id}>{open && <ReportList task={task} />}</div>
    </section>
  );
}
