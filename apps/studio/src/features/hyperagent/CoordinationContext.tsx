import { useId, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { WorkItemLink } from "./WorkItemLink";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { CoordinationMemorySource } from "./CoordinationMemorySource";
import { ResultSourceLink } from "./WorkspaceReports";
import "./coordination-context.css";

const labels: Record<string, string> = {
  user_input: "Original instruction",
  file_handoff: "Designated file",
  requirement: "Original requirement",
  memory: "Coordination memory",
  work_item: "Work item",
  delivery: "Final reply",
  workspace_report: "Workspace report",
};

function OriginalInput({ goal, source }: { goal: string; source: RecordValue }) {
  const t = useTranslation();
  const revision = number(source.input_revision);
  const page = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: goal }, query: { input_revision: revision, plan_view: "summary" },
  });
  if (page.error) return <p role="alert">{page.error.message}</p>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const original = page.rows.find(row => row.id === source.input_id && row.input_revision === revision);
  if (original) {
    if (source.kind === "file_handoff") {
      const file = records(original.file_handoffs).find(rule => rule.id === source.resource_id &&
        rule.version === source.version && rule.status === "active");
      if (file) return <div className="hyper-basis-quote" data-no-i18n>
        <code>{text(file.path)}</code><p>{text(file.required_result)}</p>
      </div>;
    } else {
      const value = text(original.text);
      const excerpt = source.kind === "requirement"
        ? Array.from(value).slice(number(source.start_offset), number(source.end_offset)).join("") : value;
      return <blockquote className="hyper-basis-quote" data-no-i18n>{excerpt}</blockquote>;
    }
  }
  return <p>{t("Source unavailable")}</p>;
}

function PlanningPassages({ goal, receipt, source }: { goal: string; receipt: string; source: RecordValue }) {
  const t = useTranslation();
  const originalPanel = useId();
  const [showOriginal, setShowOriginal] = useState(false);
  const page = useCoordinationPage("listHyperContextInputPassages", {}, {
    objective_id: goal, receipt_id: receipt, input_id: text(source.input_id),
  });
  const excerpts = page.row.mode === "excerpts";
  return <div className="hyper-planning-passages">
    <PageMessage page={page} empty="Read as background while preparing the plan." />
    {page.loaded && !page.error && <>
      {page.rows.length > 0 && <>
        <small>{t(excerpts ? "Excerpts sent for final planning" : "Complete input sent for final planning")}</small>
        <div className="hyper-passage-scroll">
          {page.rows.map(row => <blockquote key={String(row.start)} className="hyper-basis-quote" data-no-i18n>
            {text(row.text)}
          </blockquote>)}
        </div>
      </>}
      <Pager page={page} />
      {(excerpts || page.row.original_differs === true) && <>
        <button className="text-button" type="button" aria-expanded={showOriginal} aria-controls={originalPanel}
          onClick={() => setShowOriginal(!showOriginal)}>
          <Glyph name={showOriginal ? "caret" : "chevron"} size={12} />{t("View complete instruction")}
        </button>
        <div id={originalPanel} className="hyper-passage-scroll">
          {showOriginal && <OriginalInput goal={goal} source={source} />}
        </div>
      </>}
    </>}
  </div>;
}

function Sources({ goal, receipt }: { goal: string; receipt: string }) {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperContextSources", {}, { objective_id: goal, receipt_id: receipt });
  const [selected, select] = useState("");
  return <>
    <PageMessage page={page} empty="No recorded sources for this decision." />
    <ul className="hyper-basis-sources">
      {page.rows.map(source => {
        const id = text(source.kind) + ":" + text(source.resource_id);
        const open = selected === id;
        const revision = number(source.version);
        const label = t(labels[text(source.kind)]);
        const method = source.kind === "memory" && source.retrieval_method;
        const title = <>{label} <small>· {t("Revision")} {revision}
          {method === "keyword" && <> · {t("Keyword match")}</>}
          {method === "semantic" && <> · {t("Semantic match")}</>}
        </small></>;
        const toggle = () => select(open ? "" : id);
        return <li key={id}>
          {source.available === false || !source.included ? <>
            {title}<small>{t(source.included ? "Source unavailable" : "Excluded from this request")}</small>
          </> : source.report ? <>
            <span>{title}</span>
            <ResultSourceLink goal={goal} source={record(source.report)} />
          </> : source.kind === "work_item" ? (
            <WorkItemLink goal={goal} task={text(source.resource_id)} label={text(source.label) || label}
              open={open} onToggle={toggle} />
          ) : <>
            <button type="button" className="text-button" aria-expanded={open} onClick={toggle}>
              <Glyph name={open ? "caret" : "chevron"} size={12} />{title}
            </button>
            {open && (source.kind === "memory" ? <CoordinationMemorySource source={source} />
              : source.kind === "user_input" && source.has_planning_passages === true
                ? <PlanningPassages goal={goal} receipt={receipt} source={source} />
              : <OriginalInput goal={goal} source={source} />)}
          </>}
        </li>;
      })}
    </ul>
    <Pager page={page} />
  </>;
}

function ClearContext({ goal, epoch, database, cleared, reload }: {
  goal: string; epoch: number; database: string; cleared: (epoch: number) => void; reload: () => Promise<unknown>;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const token = useRef<string | null>(null);
  async function clear() {
    if (busy) return;
    setBusy(true);
    setError("");
    token.current ??= crypto.randomUUID();
    try {
      const result = await api.mutate("clearHyperObjectiveContext", {
        path: { objective_id: goal }, body: { database_epoch: database },
        headers: { "If-Match": '"' + epoch + '"', "Idempotency-Key": token.current },
      });
      cleared(number(record(result.data).context_epoch));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      await reload().catch(() => {});
    } finally {
      setBusy(false);
    }
  }
  return <div className="hyper-basis-clear">
    {error && <p role="alert">{error}</p>}
    {confirm ? <>
      <p>{t(
        "Pending coordination decisions will restart from saved instructions. Workspace tasks and approvals stay active.",
      )}</p>
      <div><Button danger disabled={busy} onClick={() => void clear()}>Confirm clear</Button>
        <Button disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button></div>
    </> : <button type="button" className="text-button" onClick={() => setConfirm(true)}>
      {t("Clear coordination context")}
    </button>}
  </div>;
}

function Decisions({ goal, decision, cleared }: {
  goal: string; decision?: string; cleared: (epoch: number) => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const page = useCoordinationPage("getHyperObjectiveContext", decision ? { decision_id: decision } : {},
    { objective_id: goal });
  const [selected, select] = useState("");
  const epoch = number(page.row.context_epoch);
  return <div className="hyper-basis-content">
    <PageMessage page={page}
      empty={decision ? "No recorded sources for this decision." : "No recorded decisions in this context."} />
    <ol className="hyper-basis-decisions">
      {page.rows.map(row => {
        const id = text(row.id), open = selected === id;
        const time = new Date(text(row.prepared_at));
        return <li key={id}>
          <button type="button" className="hyper-basis-decision" aria-expanded={open}
            onClick={() => select(open ? "" : id)}>
            <Glyph name={open ? "caret" : "chevron"} size={13} />
            <span><strong>{t(row.kind === "planning" ? "Task planning" : "Workspace report analysis")}</strong>
              <span data-no-i18n>{text(row.model_ref)}</span>
              <small>{Number.isFinite(time.getTime()) && <time dateTime={text(row.prepared_at)}>
                {time.toLocaleString(preferences.language, { dateStyle: "short", timeStyle: "short" })}
              </time>} · {t("Sources")} {number(row.source_count)}</small>
            </span>
          </button>
          {open && <Sources goal={goal} receipt={id} />}
        </li>;
      })}
    </ol>
    <Pager page={page} />
    {!decision && epoch > 0 && <ClearContext key={text(page.row.database_epoch) + ":" + epoch}
      goal={goal} database={text(page.row.database_epoch)} epoch={epoch} cleared={cleared} reload={page.reload} />}
  </div>;
}

const fallbackReasons: Record<string, string> = {
  model_service_unavailable: "The selected provider was temporarily unavailable.",
  model_rate_limited: "The selected provider reached its request limit.",
  model_connection_failed: "The connection to the selected provider failed.",
  sdk_worker_connection_failed: "The connection to the selected provider failed.",
  model_timeout: "The selected model did not respond in time.",
  sdk_worker_timeout: "The selected model did not respond in time.",
  required_source_route_denied: "The required sources did not authorize the selected route.",
};

export function CoordinationBasis({ goal, decision, epoch = 0, fallback }: {
  goal: string; decision?: string; epoch?: number; fallback?: unknown;
}) {
  const t = useTranslation();
  const id = useId();
  const [open, setOpen] = useState(false);
  const [cleared, setCleared] = useState(0);
  const switched = record(fallback);
  return <section className="hyper-source-checklist hyper-basis">
    <button type="button" aria-controls={id} aria-expanded={open} onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={13} />
      <strong>{t(decision ? "Decision sources" : "Coordination context")}</strong>
    </button>
    <div id={id}>{open && <>
      {!!switched.model_ref && <div className="hyper-fallback-route">
        <span>{t("Fallback model")}</span>
        <span className="hyper-fallback-models">
          <bdi data-no-i18n>{text(switched.from_model_ref)}</bdi>
          <span aria-hidden="true">→</span>
          <bdi data-no-i18n>{text(switched.model_ref)}</bdi>
        </span>
        <small>{t(fallbackReasons[text(switched.reason)]
          || "The selected model could not complete the request.")}</small>
      </div>}
      <Decisions key={[goal, decision, Math.max(epoch, cleared)].join(":")}
        goal={goal} decision={decision} cleared={setCleared} />
    </>}</div>
  </section>;
}
