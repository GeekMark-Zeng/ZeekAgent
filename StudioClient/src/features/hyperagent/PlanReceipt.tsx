import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { Pager } from "./CoordinationPage";
import { PlanRequirements } from "./assignment-navigation";
import { LastJointCheck } from "./LastJointCheck";
import { RequirementText } from "./RequirementText";

const planningReasons: Record<string, string> = {
  source_quotes_overlap:
    "Two assignments cite overlapping parts of your instruction. Ask HyperAgent to revise the plan using a separate excerpt for each requirement.",
  source_quote_ambiguous:
    "A quoted passage occurs more than once in your instruction. Ask HyperAgent to revise the plan with a more specific excerpt.",
  source_quote_missing: "The proposal cites text that could not be verified against the original messages.",
  source_input_missing: "The proposal cites text that could not be verified against the original messages.",
  model_not_configured: "Choose a coordination model, then retry.",
  model_authentication_failed: "The provider rejected the API key. Update authentication in provider settings.",
  model_permission_denied: "The provider denied access. Check the account and model permissions.",
  model_not_found: "The provider could not find the model or API route. Check the model, protocol, and base URL.",
  model_rate_limited: "The provider reported a rate or quota limit. Check account limits before retrying.",
  model_timeout: "The provider request timed out. Check connectivity and retry.",
  model_connection_failed: "Could not connect to the provider. Check the base URL, network, and TLS configuration.",
  model_service_unavailable: "The provider reported a server error. Try again later.",
  source_requirement_replaced: "The proposal assigns an outcome the user has already replaced.",
  native_recipient_unclear: "The proposed outcomes could not be matched to the tasks you named.",
  required_source_route_denied:
    "Earlier messages are restricted to their original model route.",
  coordination_memory_changed: "A coordination preference changed while the model was working.",
  coordination_source_changed: "The original instruction or its designated files changed.",
  dependency_cycle: "The proposed work contains a circular dependency.",
  dependency_target_missing:
    "A prerequisite refers to an outcome outside this plan.",
  duplicate_dependency: "The plan repeated the same prerequisite.",
  dependency_result_missing: "A prerequisite did not specify a deliverable.",
  invalid_planning_response: "The coordinator returned an incomplete plan.",
  coordination_history_window_full:
    "The required source excerpts together exceed this model's input window.",
  invalid_planning_excerpt:
    "The proposal cites text that could not be verified against the original messages.",
};

export function planStatus(value: string) {
  if (value === "queued") return "Awaiting coordination";
  if (value === "planning") return "Preparing a proposal";
  if (value === "blocked") return "Coordination needs attention";
  if (value === "proposed") return "Proposal ready";
  if (value === "superseded") return "Included in a later revision";
  return "";
}

function ProposalList({ proposals, plan }: { proposals: unknown[]; plan: RecordValue }) {
  const t = useTranslation();
  const [page, setPage] = useState(0);
  const size = 20;
  const last = Math.max(0, Math.ceil(proposals.length / size) - 1);
  const visible = Math.min(page, last);
  const start = visible * size;
  return <div className="hyper-original-items">
    <ol start={start + 1}>
      {proposals.slice(start, start + size).map((value, offset) => {
        const row = record(value);
        return <li key={start + offset}>
          <span data-no-i18n>{text(row.outcome)}</span>
          {!!row.workspace_reference && <small>
            <Glyph name="folder" size={13} /><span data-no-i18n>{text(row.workspace_reference)}</span>
          </small>}
          {records(plan.source_assignments).filter(item => item.owner_index === start + offset).map((item, i) =>
            <RequirementText key={i} value={text(item.quote)} />)}
          {records(plan.dependencies).filter(edge => edge.downstream_index === start + offset).map((edge, i) =>
            <small key={i}>{t("Required deliveries")} · <span data-no-i18n>
              {text(record(proposals[Number(edge.upstream_index)]).outcome)} → {text(edge.required_result)}
            </span></small>)}
        </li>;
      })}
    </ol>
    {last > 0 && <div className="hyper-original-footer">
      <span data-no-i18n>{start + 1}–{Math.min(start + size, proposals.length)} / {proposals.length}</span>
      <Pager page={{
        number: visible + 1,
        previous: visible > 0 ? () => setPage(visible - 1) : undefined,
        next: visible < last ? () => setPage(visible + 1) : undefined,
      }} />
    </div>}
  </div>;
}

function OriginalPlan({ goal, input, revision, job }: {
  goal: string; input: string; revision: number; job: string;
}) {
  const t = useTranslation();
  const page = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: goal }, query: { input_revision: revision, limit: 1, plan_view: "full" },
  });
  if (page.error) return <div role="alert">
    <p>{page.error.message}</p><Button icon="refresh" onClick={() => void page.reload().catch(() => {})}>Retry</Button>
  </div>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const row = page.rows.find(item => item.id === input && item.input_revision === revision);
  const receipt = record(row?.planning);
  const proposals = record(receipt.plan).proposals;
  return receipt.job_id === job && Array.isArray(proposals) && proposals.length
    ? <>{!!receipt.summary && <p data-no-i18n>{text(receipt.summary)}</p>}
        <ProposalList proposals={proposals} plan={record(receipt.plan)} /></>
    : <p>{t("Source unavailable")}</p>;
}

type PlanProps = {
  receipt: RecordValue;
  goal: string;
  input: string;
  revision: number;
  targets?: RecordValue[];
  partial?: boolean;
  handoffs?: unknown;
  children?: ReactNode;
};

function AssignedPlan(props: PlanProps) {
  const requirements = useQuery("listHyperRequirements", {
    path: { objective_id: props.goal }, query: { limit: 50 },
  });
  return <PlanView {...props} requirements={requirements.rows} />;
}

export function PlanReceipt(props: PlanProps) {
  return props.targets?.length ? <AssignedPlan {...props} /> : <PlanView {...props} />;
}

function PlanView({
  receipt,
  goal,
  input,
  revision,
  targets,
  partial = false,
  handoffs,
  requirements = [],
  children,
}: PlanProps & { requirements?: RecordValue[] }) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const [open, setOpen] = useState(false);
  const panel = useId();
  const plan = record(receipt.plan);
  const summary = text(receipt.summary) || text(plan.summary);
  const reason = text(receipt.reason);
  const assigned = targets?.filter(row => row.state === "registered" && row.instruction_received === true) ?? [];
  const known = !!targets?.length;
  const original = requirements.filter(item => item.source_input_id === input && item.state !== "replaced");
  const separate = original.filter(item => item.separate_acceptance === true);
  const joint = original.filter(item => item.separate_acceptance !== true && (records(item.participants).length > 1 ||
    ["joint_verified", "joint_evidence_required"].includes(text(item.state))));
  const jointOwner = joint.map(item => records(item.participants).find(person =>
    person.task_id && person.task_id === item.owner_task_id)).find(Boolean);
  const file = records(handoffs).find(file => jointOwner?.workspace_id &&
    file.recipient_workspace_id === jointOwner.workspace_id && ["active", "revoked"].includes(text(file.status)));
  const lead = file
    ? t(file.status === "revoked"
      ? "The file grant for {file} from {supplier} to {owner} was withdrawn."
      : "{owner} is responsible for joint verification using {file} from {supplier}.")
      .replace("{owner}", text(file.recipient_name)).replace("{file}", text(file.path))
      .replace("{supplier}", text(file.producer_name))
    : jointOwner?.workspace_name
      ? t("{owner} is responsible for checking the workspaces together.")
        .replace("{owner}", text(jointOwner.workspace_name))
      : "";
  if (!summary && !known && receipt.status !== "blocked") return children ?? null;
  const workspaces = [...new Set(assigned.map(row => text(record(row.workspace).name) || text(row.workspace_reference))
    .filter(Boolean))];
  let heading = t(summary ? "Proposed work" : "Coordination needs attention");
  if (known) {
    if (assigned.length && !partial && assigned.length === targets.length &&
        workspaces.length > 0 && workspaces.length <= 3)
      heading = t("Assigned to {workspaces}").replace("{workspaces}",
        new Intl.ListFormat(preferences.language, { type: "conjunction" }).format(workspaces));
    else if (assigned.length) heading = t("Workspace assignments");
    else if (targets.every(row => row.state === "registered")) heading = t("Work items registered");
    else heading = t("Work allocation proposal");
  }
  const showPlan = !!summary || known;
  return (
    <section className="hyper-plan" aria-label={heading}>
      {!!lead && <p className="hyper-coordination-lead" data-no-i18n>{lead}</p>}
      <div className={showPlan ? "hyper-plan-panel" : "hyper-plan-warning"}>
        <header className="hyper-plan-header">
          <strong className="hyper-plan-heading">
            <Glyph name={showPlan ? "branch" : "warning"} size={16} />
            {heading}
          </strong>
          {!!summary && !Array.isArray(plan.proposals) && (
            <button
              type="button"
              className="hyper-original-toggle"
              aria-expanded={open}
              aria-controls={panel}
              onClick={() => setOpen(!open)}
            >
              <Glyph name="history" size={14} />
              {t("Original proposal")}
              <Glyph name={open ? "down" : "right"} size={12} />
            </button>
          )}
        </header>
        {showPlan ? (
          <>
            {summary && !known && !open && (
              <p className="hyper-plan-summary" data-no-i18n>{summary}</p>
            )}
            {!open && <PlanRequirements.Provider value={original}>{children}</PlanRequirements.Provider>}
            {!open && joint.length > 0 && <div className="hyper-plan-acceptance">
              <strong><Glyph name="checklist" size={14} />{t("Joint acceptance")}</strong>
              {joint.slice(0, 2).map(item => <div key={text(item.id)}>
                <RequirementText value={text(item.text)} />
                <LastJointCheck key={text(record(item.last_joint_attempt).process_id)} goal={goal} item={item} />
              </div>)}
            </div>}
            {!open && separate.length > 0 && <div className="hyper-plan-acceptance">
              <strong><Glyph name="checklist" size={14} />{t("Per-workspace acceptance")}</strong>
              {separate.slice(0, 2).map(item => <RequirementText key={text(item.id)} value={text(item.text)} />)}
            </div>}
            {Array.isArray(plan.proposals) ? (
              children == null && <div className="hyper-original-plan">
                <ProposalList proposals={plan.proposals} plan={plan} />
              </div>
            ) : (
              <div id={panel} className="hyper-original-plan" hidden={!open}>
                {open && (
                  <OriginalPlan goal={goal} input={input} revision={revision} job={text(receipt.job_id)} />
                )}
              </div>
            )}
          </>
        ) : (
          <>
            <p>{t(planningReasons[reason] ||
              "Planning stopped before the proposal was accepted. Ask HyperAgent to revise the plan in this goal.")}</p>
            {reason && <details className="hyper-report-originals">
              <summary>{t("Technical details")}</summary>
              <code data-no-i18n>{reason}</code>
            </details>}
          </>
        )}
      </div>
    </section>
  );
}
