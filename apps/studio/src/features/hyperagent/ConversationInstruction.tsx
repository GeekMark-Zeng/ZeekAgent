import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { Pager, useCursorPage } from "../shared/CursorPage";
import type { Entry } from "./coordination-timeline";
import { HyperMessage, UserInstruction } from "./CoordinationTranscript";
import { RecordedFiles } from "./FileHandoffs";
import { PlanReceipt } from "./PlanReceipt";
import { QueryError } from "./QueryError";
import { WorkItemSettingsReceipt } from "./WorkItemSettingsReceipt";
import { WorkspaceRegistrationReceipt } from "./WorkspaceRegistrationReceipt";
import { WorkspaceReplyContent } from "./WorkspaceReplyContent";
import { AddressedDeliveries } from "./WorkspaceReports";
import { WorkspaceTargets } from "./WorkspaceTargets";

type Context = {
  objective: string;
  epoch: string;
  revision: number;
  live: boolean;
  canSelectOriginal: boolean;
};

export function instructionEntries(
  row: RecordValue, input: RecordValue, context: Context, standalone: boolean, latest: boolean,
): Entry[] {
  const id = text(row.id);
  const time = text(row.created_at);
  const goal = text(row.objective_id) || context.objective;
  const replyId = "reply-" + text(row.input_id || row.id);
  const user = <UserInstruction row={row} status="" source={standalone} />;
  const plan = record(input.planning);
  const inquiry = record(input.inquiry);
  const directories = records(input.workspace_registrations);
  // Plan summaries are work titles. The decision record owns them, not the reply stream.
  const summary = text(inquiry.summary || record(inquiry.analysis).summary);
  const live = context.live && goal === context.objective;
  const preparing = live && (plan.input_revision ?? input.input_revision) === context.revision &&
    (plan.status === "queued" || plan.status === "planning");
  const reviewing = inquiry.status === "queued" || inquiry.status === "running";
  const pending = preparing || reviewing ||
    directories.some(item => item.status === "queued" || item.status === "running" || item.status === "cancelling");
  const grouped = !!(directories.length || input.profile_edit || input.reporting ||
    records(input.setting_changes).length || records(input.deliveries).length ||
    records(input.file_handoffs).length || input.additional_targets_plan_revision);
  const instruction = { id, time, goal, body: standalone ? <article>{user}</article> : user };
  const showInquiry = !!inquiry.kind && (!reviewing || live);
  if (!summary && !showInquiry && !grouped && !preparing && plan.status !== "blocked") return [instruction];

  const model = text(inquiry.model_ref || plan.model_ref);
  const modelName = model.slice(model.indexOf("/") + 1);
  const respondedAt = text(inquiry.responded_at || plan.responded_at || row.responded_at);
  const reply = <HyperMessage author="assistant" as="div" role="group" aria-label="HyperAgent"
    sentAt={respondedAt || (grouped ? text(input.created_at) : undefined)}
    messageId={replyId} quotable={!pending} aria-busy={pending}
    title={[modelName, text(plan.provider_name)].filter(Boolean).join(" · ") || undefined}>
    {grouped && <InputReceipts row={input} goal={goal} context={context} latest={latest} />}
    {plan.status === "blocked" && <PlanReceipt receipt={plan} goal={goal}
      input={text(row.input_id || row.id)} revision={number(plan.input_revision)} />}
    {preparing && <PreparingPlan running={plan.status === "planning"} />}
    {(!!summary || showInquiry) && <InquiryMessage summary={summary} inquiry={inquiry} />}
  </HyperMessage>;
  if (grouped) {
    return [{ id, time, goal, pending, groupedReply: replyId, body: <article>{user}{reply}</article> }];
  }
  return [instruction, { id: replyId, goal, pending, body: reply,
    time: respondedAt || time }];
}

function InputReceipts({ row, goal, context, latest }: {
  row: RecordValue; goal: string; context: Context; latest: boolean;
}) {
  const t = useTranslation();
  const deliveries = records(row.deliveries);
  return <>
    {!!row.profile_edit && <ProfileReceipt edit={record(row.profile_edit)} />}
    {!!row.reporting && <p>{t("Delivery instructions saved")}</p>}
    {records(row.setting_changes).map(change =>
      <WorkItemSettingsReceipt key={text(change.task_id)} goal={goal} change={change} />)}
    {records(row.workspace_registrations).map(item =>
      <WorkspaceRegistrationReceipt key={text(item.job_id) || text(item.root_path)} item={item} />)}
    {deliveries.length > 0 && <AddressedDeliveries goal={goal} rows={deliveries}
      compact={!row.additional_targets_plan_revision} />}
    {!!row.additional_targets_plan_revision && <AdditionalRecipients
      id={goal} epoch={context.epoch} source={number(row.input_revision)} expanded={latest}
      enabled={context.canSelectOriginal && context.objective === goal &&
        row.additional_targets_plan_revision === context.revision} />}
    <RecordedFiles value={row.file_handoffs} goal={goal} epoch={context.epoch} />
  </>;
}

function PreparingPlan({ running }: { running: boolean }) {
  const t = useTranslation();
  return <ActivityStatus running icon={running ? "sparkle" : "clock"}
    label={t(running ? "Thinking..." : "Awaiting coordination")} />;
}

function InquiryMessage({ summary, inquiry }: { summary: string; inquiry: RecordValue }) {
  const t = useTranslation();
  if (summary) return <WorkspaceReplyContent source={{}} fallback={summary} brief />;
  if (inquiry.status === "queued" || inquiry.status === "running") {
    return <ActivityStatus running icon="sparkle" label={t("Thinking...")} />;
  }
  if (inquiry.kind !== "status") return <p>{t("I couldn’t finish checking the reports.")}</p>;
  const snapshot = record(inquiry.snapshot);
  if (snapshot.review_required) return <p>{t("The task needs a recovery review before I can continue.")}</p>;
  if (snapshot.closure === "completed") {
    return <p>{t(snapshot.delivery_id ? "I’ve finished reviewing the work." : "Workspace execution finished")}</p>;
  }
  if (snapshot.intent === "stopped") return <p>{t("This objective was stopped.")}</p>;
  if (snapshot.intent === "paused") return <p>{t("The task is paused.")}</p>;
  return <p>{t("The task is still open.")}</p>;
}

function AdditionalRecipients({ id, epoch, source, enabled, expanded }: {
  id: string; epoch: string; source: number; enabled: boolean; expanded: boolean;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(expanded);
  const page = useCursorPage("listHyperTargetResolutions", { input_revision: source }, { objective_id: id }, open);
  return (
    <details className="hyper-additional-recipients" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>{t("Additional recipients")}</summary>
      {open && (page.error ? <QueryError message={page.error.message} retry={page.reload} />
        : page.loaded ? <>
          <WorkspaceTargets rows={page.rows} enabled={enabled} adoptionScope={{ objective: id, epoch }} />
          <Pager page={page} />
        </> : <p role="status">{t("Loading…")}</p>)}
    </details>
  );
}

function ProfileReceipt({ edit }: { edit: RecordValue }) {
  const t = useTranslation();
  const label = edit.action === "add" ? "Alias recorded"
    : edit.action === "remove" ? "Alias removed" : "Alias renamed";
  return (
    <section className="hyper-plan">
      <header>
        <Glyph name="folder" size={15} />
        <strong>{t(label)}</strong>
        <span data-no-i18n>{text(edit.workspace_name)}</span>
      </header>
      <p data-no-i18n>{[text(edit.previous_alias), text(edit.alias)].filter(Boolean).join(" → ")}</p>
    </section>
  );
}
