import { useId, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { records, text } from "../../state/records";
import { Glyph } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { WorkItemLink } from "./WorkItemLink";

const labels: Record<string, string> = {
  unassigned: "No acceptance owner",
  awaiting_workspace: "Workspace selection pending",
  awaiting_evidence: "Awaiting verification evidence",
  joint_evidence_required: "Joint verification needed",
  local_verified: "Local verification passed",
  joint_verified: "Joint verification passed",
  evidence_stale: "Evidence needs rechecking",
  review_required: "Recovery review required",
};

function Outcomes({ goal }: { goal: string }) {
  const page = useCoordinationPage("listHyperRequirements", {}, { objective_id: goal });
  const t = useTranslation();
  const [expanded, setExpanded] = useState("");
  return (
    <>
      <PageMessage page={page} empty="No delivery requirements." />
      <ol className="hyper-requirement-list">
        {page.rows.map((item) => {
          const status = t(labels[text(item.state)] ?? text(item.state));
          return (
            <li key={text(item.id)}>
              <p data-no-i18n>{text(item.text)}</p>
              <small data-status={text(item.state)} data-optional={item.required === false || undefined}>
                {item.required === false ? t("Optional · {status}").replace("{status}", status) : status}
              </small>
              {records(item.participants).map((person, index) => {
                const id = text(person.task_id), key = text(item.id) + ":" + index;
                const label = text(person.workspace_name) || text(person.outcome);
                if (!id) return <span key={key} data-no-i18n>{label}</span>;
                const open = key === expanded;
                return (
                  <WorkItemLink key={key} goal={goal} task={id} label={label} title={text(person.outcome)}
                    role={id === item.owner_task_id ? "Acceptance owner" : undefined}
                    open={open} onToggle={() => setExpanded(open ? "" : key)} />
                );
              })}
            </li>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

export function DeliveryChecklist({ goal, revision }: { goal: string; revision: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <Localized>
      <section className="hyper-source-checklist">
        <button type="button" aria-controls={id} aria-expanded={open} onClick={() => setOpen(!open)}>
          <Glyph name={open ? "caret" : "chevron"} size={13} />
          <strong>Delivery checklist</strong>
        </button>
        <div id={id}>{open && <Outcomes key={revision} goal={goal} />}</div>
      </section>
    </Localized>
  );
}
