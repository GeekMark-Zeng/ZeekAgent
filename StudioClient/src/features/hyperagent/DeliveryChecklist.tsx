import { useId, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { requirementLabels } from "./acceptance-markdown";
import { BrowserReportLink } from "./BrowserReportLink";
import { LastJointCheck } from "./LastJointCheck";
import { RequirementText } from "./RequirementText";
import { Glyph } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { CoordinationInstruction } from "./CoordinationMemorySource";
import { WorkItemLink } from "./WorkItemLink";

function RequirementEvidence({ goal, value }: { goal: string; value: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const [open, setOpen] = useState(false);
  const id = useId();
  const task = useQuery("getHyperTask", { path: { task_id: text(value.task_id) }, query: { objective_id: goal } }, open);
  const joint = record(value.joint), check = record(joint.check), file = record(joint.source);
  const owned = task.row.id === value.task_id && task.row.run_id === value.run_id &&
    record(task.row.execution).generation === value.generation;
  return <div className="hyper-requirement-evidence">
    <button type="button" className="text-button" aria-expanded={open} aria-controls={id}
      onClick={() => setOpen(!open)}><Glyph name="file" size={13} />{t("View evidence")}</button>
    {open && <div id={id}>
      <p data-no-i18n>{text(value.check)}</p>
      {!!file.path && <p data-no-i18n>{text(file.path)} · v{number(file.publication_version)}</p>}
      {!!check.read && <p data-no-i18n>{[record(check.write), record(check.read)]
        .map(exchange => text(exchange.method) + " " + number(exchange.status)).join(" → ")}</p>}
      {owned && !!task.row.session_id && !!value.message_id && <button className="text-button" type="button" onClick={() => {
        client.selectWorkspace(text(task.row.workspace_id));
        client.selectSession(text(task.row.session_id), { kind: "message", id: text(value.message_id),
          version: number(value.message_version), digest: text(value.message_digest),
          runId: text(value.run_id), generation: number(value.generation) });
      }}>{t("Open final reply")} <Glyph name="right" size={12} /></button>}
      {owned && !!joint.report_artifact_id && <BrowserReportLink task={task.row} report={joint} />}
      {task.error && <p role="alert">{task.error.message}</p>}
    </div>}
  </div>;
}

function ReplacementInstruction({ goal, source, revision }: { goal: string; source: string; revision: number }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const id = useId();
  return <>
    <button type="button" className="text-button" aria-expanded={open} aria-controls={id}
      aria-label={t("View replacement instruction")} onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={12} />
      {t("Replaced by instruction {revision}").replace("{revision}", String(revision))}
    </button>
    <div id={id} className="hyper-passage-scroll">
      {open && <CoordinationInstruction basis={{ objective_id: goal, input_id: source, input_revision: revision }} />}
    </div>
  </>;
}

function Outcomes({ goal }: { goal: string }) {
  const page = useCoordinationPage("listHyperRequirements", {}, { objective_id: goal });
  const t = useTranslation();
  const [expanded, setExpanded] = useState("");
  return (
    <>
      <PageMessage page={page} empty="No delivery requirements." />
      <ol className="hyper-requirement-list">
        {page.rows.map((item) => {
          const status = t(requirementLabels[text(item.state)] ?? "Source unavailable");
          return (
            <li key={text(item.id)} data-state={text(item.state)}>
              <RequirementText value={text(item.text)} />
              {item.state === "replaced" ? <ReplacementInstruction goal={goal}
                source={text(item.replacement_input_id)} revision={number(item.replacement_input_revision)} />
              : <small data-status={text(item.state)} data-optional={item.required === false || undefined}>
                {item.required === false ? t("Optional · {status}").replace("{status}", status) : status}
              </small>}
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
              {!!record(item.evidence).task_id && <RequirementEvidence goal={goal} value={record(item.evidence)} />}
              {!!item.last_joint_attempt && <LastJointCheck key={text(record(item.last_joint_attempt).process_id)}
                goal={goal} item={item} />}
            </li>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

export function DeliveryChecklist({ goal, revision, initiallyOpen = false }: {
  goal: string; revision: string; initiallyOpen?: boolean;
}) {
  const [open, setOpen] = useState(initiallyOpen);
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
