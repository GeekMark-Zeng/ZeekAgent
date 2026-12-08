import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import { MarkdownMessage } from "../../MarkdownMessage";
import type { NoticeFocus, OpenNoticeObjective } from "./coordination-notices";
import { LatestWorkspaceProgress, useLatestWorkspaceProgress } from "./LatestWorkspaceProgress";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { useComposerHeight } from "../conversation/use-composer-height";
import { goalCommand } from "../conversation/goal-command";
import { isInputMethodKey } from "../shared/input-method";
import { CopyTextButton } from "../shared/CopyTextButton";
import { Pager, useCursorPage } from "../shared/CursorPage";
import { CoordinatorModel } from "./CoordinatorModel";
import { CoordinationViewport, HyperMessage, UserInstruction } from "./CoordinationTranscript";
import { QuotePreview, readMessageQuote, type MessageQuote } from "./ConversationQuotes";
import { ConversationTurn } from "./ConversationTurn";
import { CoordinationBasis } from "./CoordinationContext";
import { InquiryResponse, ResultSourceLink } from "./WorkspaceReports";
import { DeliveryReceipt, UnacceptedDelivery } from "./DeliveryReceipt";
import { assessmentDigest } from "./settled-workspace-report";
import { CoordinationUpdate } from "./CoordinationUpdates";
import { coordinationTimeline, transcriptDividers } from "./coordination-timeline";
import { useTranscriptHistory } from "./use-transcript-history";
import { useReadConversation } from "./use-read-conversation";
import { briefWorkspaceSummary } from "./WorkspaceSummary";
import { WorkspaceRegistrationReceipt } from "./WorkspaceRegistrationReceipt";
import { WorkItemSettingsReceipt } from "./WorkItemSettingsReceipt";
import {
  completeFiles,
  FileHandoffEditor,
  fileDrafts,
  RecordedFiles,
  type FileDraft,
} from "./FileHandoffs";
import { PlanReceipt, planStatus } from "./PlanReceipt";
import { assignmentActivity } from "./work-item-activity";
import { TaskSettings, taskPermission, type TaskPermission } from "./TaskSettings";
import {
  WorkspaceTargets,
  isOfferedAnswer,
  workspaceReply,
  type WorkspaceReply,
} from "./WorkspaceTargets";

type Draft = {
  text: string;
  key: string;
  newConversation?: true;
  conversationTurn?: true;
  question?: string;
  recipient?: WorkspaceReply;
  files?: FileDraft[];
  fromResult?: RecordValue;
  quote?: MessageQuote;
  goal?: true;
  permission?: TaskPermission;
  settingsTurn?: string;
};
const volatileDrafts = new Map<string, Draft>();
const selectQuestion = "Choose which question to answer.";
const changedQuestion =
  "The workspace choices changed while you were typing. Choose a current question or send a new instruction.";
const unclearReceiverSettings = "Choose one explicit setting for the addressed work item.";

function objectiveDraftSlot(scope: string, epoch: string, id: string, conversation: string, session = "") {
  return JSON.stringify(["zeek-hyper-draft", scope, epoch, id, ...(!id && conversation ? ["conversation", conversation] : []),
    ...(session ? [session] : [])]);
}

function resultReference(source: RecordValue): RecordValue {
  const fields = ["id", "kind", "version", "digest", "workspace_id", "workspace_name",
    "task_id", "session_id", "run_id", "generation"];
  return Object.fromEntries(fields.map((name) => [name, source[name]]));
}

function readDraft(slot: string): Draft {
  const active = volatileDrafts.get(slot);
  if (active) return active;
  const fallback = { text: "", key: "" };
  try {
    const value = record(JSON.parse(localStorage.getItem(slot) ?? "null"));
    const target = record(value.recipient);
    const recipient: WorkspaceReply | undefined =
      typeof target.id === "string" &&
      typeof target.version === "number" &&
      target.version >= 1 &&
      (target.action === "lookup" || target.action === "answer")
        ? {
            id: target.id,
            version: target.version,
            outcome: text(target.outcome),
            action: target.action,
          }
        : undefined;
    return typeof value.text === "string" && typeof value.key === "string"
      ? {
          text: value.text,
          key: value.key,
          newConversation: value.newConversation === true || undefined,
          conversationTurn: value.conversationTurn === true || undefined,
          question: text(value.question) || undefined,
          recipient,
          files: fileDrafts(value.files),
          goal: value.goal === true ? true : undefined,
          permission: taskPermission(value.permission),
          settingsTurn: text(value.settingsTurn) || undefined,
          fromResult: value.fromResult ? resultReference(record(value.fromResult)) : undefined,
          quote: readMessageQuote(value.quote),
        }
      : fallback;
  } catch {
    return fallback;
  }
}

function saveDraft(slot: string, value: Draft) {
  const hasContent = Boolean(value.text || value.files?.length || value.fromResult || value.quote ||
    value.goal || value.permission);
  try {
    if (hasContent) localStorage.setItem(slot, JSON.stringify(value));
    else localStorage.removeItem(slot);
    volatileDrafts.delete(slot);
  } catch {
    if (hasContent) volatileDrafts.set(slot, value);
    else volatileDrafts.delete(slot);
  }
}

function RelatedDraft({ draft, reply }: { draft: Draft; reply?: WorkspaceReply | null }) {
  const t = useTranslation();
  const source = draft.fromResult;
  const recipient = reply ?? draft.recipient;
  const files = (draft.files ?? []).filter(file =>
    file.path || file.producer_workspace_id || file.recipient_workspace_id || file.required_result);
  if (!draft.text && !source && !files.length && !recipient?.outcome) return null;
  return (
    <details>
      <summary>
        <span>{t("Local draft")}</span>
        {recipient?.outcome && <> · <span data-no-i18n>{recipient.outcome}</span></>}
      </summary>
      {draft.text && <div className="hyper-stopped-text">
        <textarea readOnly rows={2} aria-label={t("Local draft")} value={draft.text} />
        <CopyTextButton content={draft.text} label="Copy draft" />
      </div>}
      {source && <p>{t("Continuing from a result")} · <span data-no-i18n>
        {text(source.workspace_name)} · v{number(source.version)}
      </span></p>}
      {files.length > 0 && <ul aria-label={t("Files to deliver")}>
        {files.map(file => (
          <li key={file.key}>
            {file.path && <code>{file.path}</code>}
            <span data-no-i18n>{[
              file.sourceLabel || file.producer_workspace_id, file.targetLabel || file.recipient_workspace_id,
            ].filter(Boolean).join(" → ")}</span>
            {file.required_result && <span data-no-i18n>{file.required_result}</span>}
          </li>
        ))}
      </ul>}
    </details>
  );
}

function StoppedObjective({ base, slot, draft, reply, error, resumeChat }: {
  base: string; slot: string; draft: Draft; reply: WorkspaceReply | null; error: string; resumeChat?: () => void;
}) {
  const t = useTranslation();
  const [saved] = useState(() => {
    // Discover scoped reply keys once. Read values only for this service, database and objective.
    const prefix = "[" + JSON.stringify(base) + ",";
    const keys = new Set([base]);
    for (const key of volatileDrafts.keys()) if (key.startsWith(prefix)) keys.add(key);
    try {
      const total = localStorage.length;
      for (let index = 0; index < total; index++) {
        const key = localStorage.key(index);
        if (key?.startsWith(prefix)) keys.add(key);
      }
    } catch {
      /* In-memory drafts remain accessible when window storage is unavailable. */
    }
    keys.delete(slot);
    return [...keys];
  });
  return (
    <footer className="hyper-stopped">
      <p role="status"><Glyph name="stop" size={14} />{t("This objective was stopped.")}</p>
      {error && <p role="alert">{t(error)}</p>}
      <RelatedDraft draft={draft} reply={reply} />
      {saved.map(key => <RelatedDraft key={key} draft={readDraft(key)} />)}
      {resumeChat && <Button type="button" icon="chat" onClick={resumeChat}>Return to conversation</Button>}
    </footer>
  );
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

export function InputHistory({
  id,
  conversation = "",
  unread,
  unreadJump,
  watchTurn,
  openGoal,
  onNewObjective,
  openNoticeObjective,
  epoch,
  onLatest,
  children,
  revision,
  onCurrentPage,
  currentCompletion,
  focus,
  onContinue,
  leading,
  pending,
  pendingQuote,
  onQuote,
  routeQuote,
  quoteJump,
  canSelectOriginal = false,
  focusedTargetRevision,
  targets,
  partialTargets,
  liveUpdates = false,
  reviewRequired = false,
  workingWorkspaces,
  settledObjective,
  objectiveLoading = false,
}: {
  id: string;
  conversation?: string;
  unread?: RecordValue;
  unreadJump?: { message_id: string };
  watchTurn?: string;
  openGoal?: (goal: string) => void;
  onNewObjective?: (goal: string, turn: string) => void;
  openNoticeObjective?: OpenNoticeObjective;
  epoch: string;
  onLatest: number;
  children?: ReactNode;
  revision?: number;
  onCurrentPage?: (visible: boolean) => void;
  currentCompletion?: string;
  focus?: NoticeFocus;
  onContinue?: (source: RecordValue) => void;
  leading?: ReactNode;
  pending?: string;
  pendingQuote?: MessageQuote;
  onQuote?: (quote: MessageQuote) => void;
  routeQuote?: (quote: MessageQuote) => boolean;
  quoteJump?: MessageQuote;
  canSelectOriginal?: boolean;
  focusedTargetRevision?: number | null;
  targets?: RecordValue[];
  partialTargets?: boolean;
  liveUpdates?: boolean;
  reviewRequired?: boolean;
  workingWorkspaces?: string[];
  settledObjective?: RecordValue;
  objectiveLoading?: boolean;
}) {
  const t = useTranslation();
  const { connected, notice } = useClient();
  const options = {
    path: { objective_id: id },
    query: { limit: 30, plan_view: "summary",
      ...((focus?.kind === "delivery" || focus?.kind === "input") && { input_revision: focus.revision }),
      ...(focus?.kind === "target" && revision && { input_revision: focusedTargetRevision || revision }) },
  };
  const hasSource = !!id && focusedTargetRevision !== null;
  const page = useTranscriptHistory("listHyperObjectiveInputs", options, hasSource, epoch);
  const showTurns = !!conversation && !focus;
  const turns = useTranscriptHistory("listHyperConversationTurns", {
    path: { conversation_id: conversation }, query: { limit: 50, ...(id && { objective_id: id }) },
  }, showTurns, epoch);
  const showReports = !!id && settledObjective?.id === id && !focus && !reviewRequired;
  const reports = useTranscriptHistory("listHyperNotifications", {
    query: { limit: 50, objective_id: id, include_stage_previews: true, include_execution_summaries: true },
  }, showReports, epoch);
  const { source: progress, settled: progressSettled } = useLatestWorkspaceProgress(id, epoch,
    showReports && settledObjective.intent !== "stopped" &&
    settledObjective.closure !== "completed" && number(settledObjective.work_item_count) > 0);
  const [localJump, setLocalJump] = useState<MessageQuote>();
  useEffect(() => { setLocalJump(undefined); }, [quoteJump, unreadJump]);
  const requestedQuote = localJump ?? quoteJump;
  const progressId = requestedQuote?.message_id.startsWith("progress-")
    ? requestedQuote.message_id.slice("progress-".length) : "";
  const needsProgress = !!id && !focus && !!progressId && progressId !== progress?.id && !!requestedQuote?.source_task_id;
  const sourceProgress = useQuery("listHyperTaskReports", {
    path: { task_id: requestedQuote?.source_task_id ?? "" }, query: { objective_id: id, report_id: progressId, limit: 1 },
  }, needsProgress);
  const originalProgress = needsProgress && !sourceProgress.error
    ? sourceProgress.rows.find(row => row.id === progressId && row.kind === "progress") : undefined;
  const watching = showTurns && watchTurn ? turns.rows.find(row => row.id === watchTurn) : undefined;
  useEffect(() => {
    if (watching?.status !== "delegated" || !watching.objective_id || watching.objective_id === id) return;
    const goal = text(watching.objective_id);
    if (onNewObjective) onNewObjective(goal, text(watching.id));
    else openGoal?.(goal);
  }, [watching, openGoal, onNewObjective, id]);
  const containsCurrent =
    hasSource && page.loaded &&
    !page.error &&
    page.rows.some((row) => row.input_revision === revision);
  useEffect(() => {
    onCurrentPage?.(containsCurrent);
  }, [containsCurrent, onCurrentPage]);
  const visible = focus?.kind === "input"
    ? page.rows.filter(row => row.id === focus.id && row.input_revision === focus.revision && row.issuer_kind !== "coordinator")
    : page.rows;
  const rows = [...visible].reverse();
  const inputIds = new Set(rows.map(row => row.id));
  const mergedTurns = new Map<string, string>();
  const chatRows = showTurns ? [...turns.rows].reverse().filter(turn => {
    if (!id || turn.status !== "delegated" || turn.objective_id !== id || !inputIds.has(turn.input_id)) return true;
    mergedTurns.set(text(turn.id), text(turn.input_id));
    return false;
  }) : [];
  const timeline = coordinationTimeline({ goal: id, inputs: rows, turns: chatRows, focus,
    progress: [progress, originalProgress].filter(row => row !== undefined),
    notices: reports.rows });
  const transcript = timeline.filter(entry => entry.kind === "input" || entry.kind === "turn").map(entry => entry.row);
  const content = useMemo(() => [page.rows, turns.rows, reports.rows, progress, originalProgress],
    [page.rows, turns.rows, reports.rows, progress, originalProgress]);
  const currentPage = !focus;
  const live = connected && currentPage && liveUpdates && !reviewRequired;
  const history = [page, turns, reports].filter(source => source.hasOlder);
  const loadingOlder = history.some(source => source.loadingOlder);
  const completion = record(settledObjective?.completion);
  const anchor = text(unread?.message_id);
  const replyId = anchor.startsWith("reply-") ? anchor.slice(6) : "";
  const seenTurn = replyId && turns.rows.find(row => row.id === replyId && row.status !== "pending");
  const seenInput = replyId && rows.find(row => row.id === replyId && (
    ["proposed", "blocked"].includes(text(record(row.planning).status)) ||
    (row.inquiry && !["queued", "running"].includes(text(record(row.inquiry).status))) ||
    row.profile_edit || row.reporting || records(row.setting_changes).length ||
    records(row.workspace_registrations).length
  ));
  const noticeId = anchor.slice(anchor.indexOf("-") + 1);
  const seenNotice = anchor.startsWith("notice-") && reports.rows.some(row =>
    row.id === noticeId && row.semantic_revision === unread?.revision);
  const seenDelivery = anchor.startsWith("delivery-") && rows.some(row =>
    records(row.completions).some(receipt => receipt.id === noticeId));
  const seenProgress = anchor.startsWith("progress-") && settledObjective?.id === id && progressSettled &&
    (!progress || progress.id === anchor.slice(9));
  useReadConversation(conversation, id, epoch, text(unread?.token), !focus && !!unread && (
    !!seenInput || (!!seenTurn && (!unread.changed_at ||
      Date.parse(text(seenTurn.responded_at)) === Date.parse(text(unread.changed_at)))) ||
    seenNotice || seenDelivery || seenProgress
  ));
  function findOlderQuote(messageId: string) {
    const anchor = messageId.replace(/^reply-/, "");
    if (!connected) return false;
    if (anchor.startsWith("progress-")) return needsProgress && !sourceProgress.loaded && !sourceProgress.error;
    if (anchor.startsWith("unaccepted-") || anchor.startsWith("notice-") && !showReports) return objectiveLoading;
    const source = anchor.startsWith("hturn_") || !id ? (showTurns ? turns : undefined)
      : anchor.startsWith("notice-") ? (showReports ? reports : undefined) : (hasSource ? page : undefined);
    if (!source || source.error || source.olderError) return false;
    if (source.loadingOlder || !source.loaded) return true;
    if (source.hasOlder) {
      void source.loadOlder();
      return true;
    }
    return false;
  }
  return (
    <CoordinationViewport rows={transcript} data={content} sent={onLatest} pending={!!pending}
      sourceId={focus?.kind === "input" ? focus.id : undefined} dividers={transcriptDividers(timeline)}
      onQuote={onQuote} quoteJump={requestedQuote} unreadJump={unreadJump} findOlderQuote={findOlderQuote}
      onUnavailableQuote={() => notice(t("Quoted message is unavailable in this conversation."))}
      resolveQuoteAnchor={messageId => {
        const prefix = messageId.startsWith("reply-") ? "reply-" : "";
        const input = mergedTurns.get(messageId.slice(prefix.length));
        return input ? prefix + input : messageId;
      }}
      onJumpQuote={quote => {
        if (routeQuote?.(quote)) setLocalJump(undefined);
        else setLocalJump({ ...quote });
      }}>
      <Localized>
        {leading}
        {showTurns && turns.error && <QueryError message={turns.error.message} retry={turns.reload} />}
        {focus?.kind === "input" && page.loaded && !page.error && !rows.length &&
          <p role="status">Original coordination request unavailable.</p>}
        {hasSource && page.error && <QueryError message={page.error.message} retry={page.reload} />}
        {showReports && reports.error && <QueryError message={reports.error.message} retry={reports.reload} />}
        {history.length > 0 && (
          <div className="hyper-history-loader">
            <button type="button" className="text-button" disabled={!connected || loadingOlder}
              onClick={() => history.forEach(source => void source.loadOlder())}>
              <Glyph name="history" size={14} /> {t(loadingOlder ? "Loading…" : "Load older messages")}
            </button>
            {history.some(source => source.olderError) && <small role="status">
              {t("Could not load older messages. Try again.")}
            </small>}
          </div>
        )}
        {id && !page.loaded && !page.error && (
          <p className="hyper-muted" role="status">
            Loading…
          </p>
        )}
        {timeline.map(entry => {
          const { row, kind } = entry;
          const key = `${kind}-${text(row.id)}`;
          if (kind === "turn")
            return <ConversationTurn key={key} row={row} epoch={epoch} openGoal={openGoal} current={currentPage} />;
          if (kind === "delivery")
            return <DeliveryReceipt key={key} receipt={row} current={row.id === currentCompletion}
              completion={completion} />;
          if (kind === "notice")
            return <CoordinationUpdate key={key} row={row} openObjective={openNoticeObjective} epoch={epoch} />;
          if (kind === "progress")
            return <LatestWorkspaceProgress key={key} source={row} />;
          if (entry.kind !== "input") return null;
          return <ObjectiveTurn key={key} row={row} id={id} epoch={epoch}
            targets={(focusedTargetRevision || revision) === row.input_revision ? targets : undefined}
            partialTargets={partialTargets} live={live} currentPlan={revision === row.input_revision}
            currentCompletion={currentCompletion} completion={completion} completions={entry.embeddedReceipts}
            onContinue={onContinue}>
            {(focusedTargetRevision || revision) === row.input_revision ? children
              : row.additional_targets_plan_revision ? (
                <AdditionalRecipients id={id} epoch={epoch} source={number(row.input_revision)}
                  enabled={canSelectOriginal && row.additional_targets_plan_revision === revision}
                  expanded={row === rows.at(-1) || focus?.kind === "input"} />
              ) : undefined}
          </ObjectiveTurn>;
        })}
        {currentPage && settledObjective?.id === id && !!assessmentDigest(settledObjective) &&
          <UnacceptedDelivery objective={settledObjective} />}
        {live && !!workingWorkspaces?.length && <ActivityStatus running icon="activity"
          label={t("Running...")} detail={workingWorkspaces.join(" · ")} />}
        {pending && <UserInstruction row={{ text: pending, reply_to: pendingQuote }}
          status="Submitting…" pending source />}
      </Localized>
    </CoordinationViewport>
  );
}

function ObjectiveTurn({
  row,
  id,
  epoch,
  currentCompletion,
  completion,
  completions,
  onContinue,
  targets,
  partialTargets,
  live,
  currentPlan,
  children,
}: {
  row: RecordValue;
  id: string;
  epoch: string;
  currentCompletion?: string;
  completion: RecordValue;
  completions: RecordValue[];
  onContinue?: (source: RecordValue) => void;
  targets?: RecordValue[];
  partialTargets?: boolean;
  live: boolean;
  currentPlan: boolean;
  children?: ReactNode;
}) {
  const { selectWorkspace, selectSession } = useClient();
  const t = useTranslation();
  const plan = record(row.planning);
  const inquiry = record(row.inquiry);
  const hasPlan = !!text(plan.summary) || !!text(record(plan.plan).summary);
  const deliveries = records(row.deliveries);
  const settingsChanges = records(row.setting_changes);
  const directories = records(row.workspace_registrations);
  const issuedByAgent = row.issuer_kind === "coordinator";
  const pendingPlan = plan.status === "queued" || plan.status === "planning";
  const planning = live && currentPlan && pendingPlan;
  const reviewing = live && inquiry.kind === "review" && ["queued", "running"].includes(text(inquiry.status));
  const hasResponse =
    issuedByAgent ||
    hasPlan ||
    plan.status === "blocked" ||
    !!row.profile_edit ||
    !!row.reporting ||
    !!directories.length ||
    !!row.inquiry ||
    !!deliveries.length ||
    !!settingsChanges.length ||
    !!records(row.file_handoffs).length ||
    !!children;
  const modelRef = text(hasPlan ? plan.model_ref : inquiry.model_ref);
  const model = modelRef.slice(modelRef.indexOf("/") + 1);
  const provider = text(plan.provider_name || record(inquiry.fallback).provider_name);
  const basis = plan.job_id ? <CoordinationBasis goal={id} decision={text(row.id)} fallback={plan.fallback} /> : null;
  return (
    <article>
      {!issuedByAgent && <UserInstruction row={row} source status={
        pendingPlan || (row.delivery_state === "proposed" && targets?.some(item => item.instruction_received))
          ? "" : deliveryLabel(text(row.delivery_state))
      } />}
      {(hasResponse || planning) && (
        <HyperMessage as="div" author="assistant" role="group" aria-label="HyperAgent" className="hyper-message"
          messageId={`reply-${text(row.id)}`} quotable={hasResponse && !planning && !reviewing}
          aria-busy={planning || reviewing} title={model ? [model, provider].filter(Boolean).join(" · ") : undefined}>
          {planning && <ActivityStatus running icon={plan.status === "planning" ? "sparkle" : "clock"}
            label={t(plan.status === "planning" ? "Thinking..." : "Awaiting coordination")}
            detail={plan.status === "planning" ? t("Preparing a proposal") : undefined} />}
          {issuedByAgent && <MarkdownMessage text={text(row.text)} />}
          {!!row.profile_edit && <ProfileReceipt edit={record(row.profile_edit)} />}
          {!!row.reporting && <p>{t("Delivery instructions saved")}</p>}
          {settingsChanges.map(change => (
            <WorkItemSettingsReceipt key={text(change.task_id)} goal={id} change={change} />
          ))}
          {directories.map(directory => <WorkspaceRegistrationReceipt
            key={text(directory.job_id) || text(directory.root_path)} item={directory}
          />)}
          {!!row.inquiry && (
            <InquiryResponse goal={id} inquiry={inquiry} onContinue={onContinue} conversation live={reviewing} />
          )}
          {deliveries.length > 0 && (
            <ul className="hyper-input-deliveries">
              {deliveries.map((delivery) => (
                <li key={text(delivery.work_item_id)}>
                  <button
                    type="button"
                    className="text-button"
                    disabled={!delivery.session_id}
                    onClick={() => {
                      selectWorkspace(text(delivery.workspace_id));
                      selectSession(text(delivery.session_id));
                    }}
                  >
                    <Glyph name="chat" size={13} />
                    <span data-no-i18n>{text(delivery.workspace_name)}</span>
                    <span data-no-i18n>{briefWorkspaceSummary(delivery.outcome)}</span>
                  </button>
                  <small>{t(recipientStatus(delivery))}</small>
                  {!!delivery.continue_from && (
                    <ResultSourceLink goal={id} source={record(delivery.continue_from)} />
                  )}
                </li>
              ))}
            </ul>
          )}
          <PlanReceipt receipt={plan} goal={id} input={text(row.id)} revision={number(row.input_revision)}
            targets={targets} partial={partialTargets} handoffs={row.file_handoffs}>
            {children}
          </PlanReceipt>
          <RecordedFiles value={row.file_handoffs} goal={id} epoch={epoch} />
          {basis}
        </HyperMessage>
      )}
      {!hasResponse && !planning && basis}
      {completions.map((receipt) => (
        <DeliveryReceipt
          key={text(receipt.id)}
          receipt={receipt}
          current={receipt.id === currentCompletion}
          completion={completion}
        />
      ))}
    </article>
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

function deliveryLabel(state: string) {
  if (state === "delivery_reporting") return "Final report";
  if (state === "coordination_preference") return "Coordination preference recorded";
  if (state === "workspace_profile") return "Workspace profile";
  if (state === "work_item_settings") return "Work-item settings";
  if (state === "workspace_registration") return "Workspace directory";
  if (state === "status_report") return "Progress inquiry";
  if (state === "report_review") return "Report inquiry";
  if (state === "addressed") return "Addressed request";
  if (state === "pending") return "Awaiting coordination";
  if (state === "held") return "On hold";
  if (state === "cancelled") return "Cancelled";
  return planStatus(state) || state;
}

function recipientStatus(delivery: RecordValue) {
  const reason = text(delivery.reason);
  if (reason === "awaiting_assignment") return "Waiting for the first assignment";
  if (reason === "execution_reference_unavailable" || reason === "ambiguous_session_task")
    return "The referenced result or execution changed";
  if (reason === "waiting_input") return "Waiting for input";
  if (reason === "waiting_approval") return "Waiting for approval";
  if (reason === "recovery_required" || reason === "recovery_review_required") return "Recovery required";
  if (reason === "required_source_route_denied") return "The source does not authorize this model route.";
  if (reason === "source_dispatch_not_authorized") return "The original permission record needs review.";
  if (delivery.state === "delivered") return "Workspace received";
  if (delivery.state === "superseded") return "Superseded";
  if (delivery.state === "pending") return reason === "paused" ? "Execution paused" : "Awaiting workspace delivery";
  return deliveryLabel(text(delivery.state));
}

export function QueryError({
  message,
  retry,
  busy = false,
}: {
  message: string;
  retry: () => Promise<unknown>;
  busy?: boolean;
}) {
  const t = useTranslation();
  return (
    <div className="hyper-read-error" role="alert">
      <span>{t(message)}</span>
      <Button icon="refresh" disabled={busy} onClick={() => void retry().catch(() => {})}>
        {t("Retry")}
      </Button>
    </div>
  );
}

export function ObjectiveConversation({
  id,
  conversation = "",
  unread,
  unreadJump,
  watchTurn,
  acceptTurn,
  resumeChat,
  draftSession,
  scope,
  epoch,
  detail,
  canSend: canDraft,
  coordinationEnabled = true,
  openNoticeObjective,
  select,
  focus,
  clearFocus,
  jumpQuote,
  quoteJump,
  objectiveLoading,
}: {
  id: string;
  conversation?: string;
  unread?: RecordValue;
  unreadJump?: { message_id: string };
  watchTurn?: string;
  acceptTurn?: (chat: string, turn: string) => void;
  resumeChat?: () => void;
  draftSession?: string;
  scope: string;
  epoch: string;
  detail: RecordValue;
  canSend: boolean;
  coordinationEnabled?: boolean;
  openNoticeObjective?: OpenNoticeObjective;
  select: (id: string) => void;
  focus?: NoticeFocus;
  clearFocus: () => void;
  jumpQuote?: (quote: MessageQuote) => void;
  quoteJump?: MessageQuote;
  objectiveLoading?: boolean;
}) {
  const { api, notice, connected } = useClient();
  const t = useTranslation();
  const canSend = canDraft && coordinationEnabled;
  const baseSlot = objectiveDraftSlot(scope, epoch, id, conversation, draftSession);
  const sessionPrompt = draftSession
    ? t("Start a new task in session {session}:").replace("{session}", draftSession)
    : "";
  const [reply, setReply] = useState<WorkspaceReply | null>(null);
  const [onCurrentPage, setOnCurrentPage] = useState(false);
  function draftSlot(target: WorkspaceReply | null) {
    return target
      ? JSON.stringify([baseSlot, target.id, target.version, target.action])
      : baseSlot;
  }
  const slot = draftSlot(reply);
  const [draft, setDraft] = useState(() => {
    const saved = readDraft(slot);
    return sessionPrompt && !saved.text ? { ...saved, text: sessionPrompt + " " } : saved;
  });
  const hasInstruction = !!draft.text.trim() && draft.text.trim() !== sessionPrompt;
  const [sending, setSending] = useState(false);
  const composerText = sending ? "" : draft.text;
  const [confirming, setConfirming] = useState(false);
  const [confirmationError, setConfirmationError] = useState<{ id: string; version: number; message: string }>();
  const [savingModel, setSavingModel] = useState(false);
  const [error, setError] = useState("");
  const [latest, setLatest] = useState(0);
  const alive = useRef(true),
    busy = useRef(false);
  const stopped = !!id && detail.intent === "stopped";
  const textarea = useComposerHeight(composerText, !stopped);
  useEffect(() => {
    if (draftSession && textarea.current) {
      const editor = textarea.current;
      editor.focus();
      editor.setSelectionRange(editor.value.length, editor.value.length);
    }
  }, [draftSession, textarea]);
  const revision = Number(record(detail.planning).input_revision) || Number(detail.input_revision) || 0;
  const hasPlan = Boolean(
    id && revision && record(detail.planning).status === "proposed",
  );
  const [pages, setPages] = useState<{ revision: number; cursors: string[] }>({
    revision,
    cursors: [],
  });
  const cursors = revision === pages.revision ? pages.cursors : [];
  const cursor = cursors.at(-1);
  const targetOptions = {
    path: { objective_id: id },
    query: {
      input_revision: Number(revision),
      limit: 20,
      ...(cursor && { cursor }),
      ...(focus?.kind === "target" && { resolution_id: focus.id }),
    },
  };
  const targetPage = useQuery(
    "listHyperTargetResolutions",
    targetOptions,
    hasPlan,
  );
  const targetKey = api.key("listHyperTargetResolutions", targetOptions);
  const visibleTasks = targetPage.rows.filter(target => target.state === "registered" && target.work_item_id)
    .map(target => text(target.work_item_id)).sort();
  const showTaskActivity = connected && onCurrentPage && !focus && hasPlan && detail.intent === "active" &&
    detail.closure !== "completed" && !detail.review_required && !targetPage.error && visibleTasks.length > 0;
  const taskOptions = { query: { limit: 50, objective_id: id,
    ...(number(detail.work_item_count) > 50 && { task_id: visibleTasks }) } };
  const taskKey = api.key("listHyperTasks", taskOptions);
  const tasks = useQuery("listHyperTasks", taskOptions, showTaskActivity);
  const activity = assignmentActivity(id, targetPage.rows, showTaskActivity && !tasks.error ? tasks.rows : []);
  useEffect(() => {
    if (showTaskActivity) return () => api.evict("listHyperTasks", taskOptions);
  }, [api, taskKey, showTaskActivity]);
  let focusedTargetRevision: number | null | undefined;
  if (focus?.kind === "target") {
    focusedTargetRevision = hasPlan && !targetPage.loaded && !targetPage.error
      ? null : number(targetPage.rows[0]?.source_input_revision, revision);
  }
  useEffect(() => {
    if (hasPlan)
      return () => api.evict("listHyperTargetResolutions", targetOptions);
  }, [api, hasPlan, targetKey]);
  const acceptChoices =
    hasPlan && detail.intent === "active" && !detail.review_required;
  const pendingTargets =
    onCurrentPage && acceptChoices
      ? targetPage.rows.filter((row) => row.state !== "registered" && !row.existing_task_required)
      : [];
  const single =
    !cursor && !targetPage.row.next_cursor && pendingTargets.length === 1
      ? pendingTargets[0]
      : undefined;
  const question = single
    ? JSON.stringify([single.id, single.version])
    : undefined;
  function chooseReply(target: WorkspaceReply | null) {
    if (busy.current) return;
    const nextSlot = draftSlot(target);
    let nextDraft = readDraft(nextSlot);
    if (
      !reply &&
      target?.action === "answer" &&
      (error === selectQuestion || error === changedQuestion) &&
      !nextDraft.text
    ) {
      nextDraft = { text: draft.text, key: "", recipient: target };
      saveDraft(nextSlot, nextDraft);
      saveDraft(slot, { text: "", key: "" });
    }
    setReply(target);
    setDraft(nextDraft);
    setError("");
    textarea.current?.focus();
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, [slot]);
  function update(value: Draft) {
    setDraft(value);
    saveDraft(slot, value);
  }
  function continueResult(source: RecordValue) {
    if (busy.current || reply || draft.files?.length) return;
    setError("");
    update({ ...draft, fromResult: resultReference(source), recipient: undefined, question: undefined, key: "" });
    textarea.current?.focus();
  }
  function takeQuote(quote: MessageQuote) {
    if (busy.current || reply) return;
    setError("");
    update({ ...draft, quote, recipient: undefined, question: undefined, key: "" });
    textarea.current?.focus();
  }
  function chooseGoal(enabled: boolean, text = draft.text) {
    update({ ...draft, text, key: "", goal: enabled || undefined, settingsTurn: undefined });
    setError("");
  }
  async function sendWorkspaceChoice(recipient: WorkspaceReply, submission: Draft) {
    const answer = recipient.action === "answer";
    const response = await api.mutate(answer ? "answerHyperTargetResolution" : "resolveHyperTarget", {
      path: { objective_id: id, ...(answer && { resolution_id: recipient.id }) },
      headers: { "Idempotency-Key": submission.key, "If-Match": `"${recipient.version}"` },
      body: answer
        ? { database_epoch: epoch, text: submission.text }
        : { database_epoch: epoch, resolution_id: recipient.id, reference: submission.text },
    });
    const accepted = record(response.data);
    const waitingForTask = accepted.state === "needs_choice" && accepted.existing_task_required === true
      && !!record(accepted.workspace).id && accepted.work_item_id === null;
    if (accepted.id !== recipient.id || accepted.objective_id !== id ||
        (answer && !waitingForTask && (accepted.state !== "registered" || !accepted.work_item_id))) {
      throw Error("Invalid workspace receipt.");
    }
  }
  async function confirmWorkspace(recipient: WorkspaceReply, workspaceId: string) {
    if (busy.current || !canSend || !acceptChoices || savingModel) return;
    const submissionSlot = JSON.stringify([draftSlot(recipient), "confirm"]);
    const prior = readDraft(submissionSlot);
    const key = prior.text === workspaceId ? prior.key : "";
    const submission = { text: workspaceId, key: key || crypto.randomUUID() };
    busy.current = true;
    saveDraft(submissionSlot, submission);
    setConfirmationError(undefined);
    setConfirming(true);
    try {
      await sendWorkspaceChoice(recipient, submission);
      if (readDraft(submissionSlot).key === submission.key) saveDraft(submissionSlot, { text: "", key: "" });
    } catch (failure) {
      if (alive.current) setConfirmationError({
        id: recipient.id,
        version: recipient.version,
        message: failure instanceof Error ? failure.message : String(failure),
      });
    } finally {
      busy.current = false;
      if (alive.current) setConfirming(false);
    }
  }
  async function submit(asNewInstruction = false) {
    if (
      busy.current ||
      !canSend ||
      savingModel ||
      !hasInstruction ||
      !completeFiles(draft.files || [])
    )
      return;
    const command = goalCommand(draft.text);
    if (command && !reply && !draft.fromResult) {
      if (command === "invalid") {
        notice(t("Use /goal, /goal on, /goal off or /goal status."));
      } else if (command === "status") {
        notice(t(draft.goal ? "New workspace tasks will use Goal." : "New workspace tasks will use Standard."));
        update({ ...draft, text: "", key: "" });
      } else {
        chooseGoal(command === "on", "");
        textarea.current?.focus();
      }
      return;
    }
    const canAnswer = !draft.fromResult && !draft.files?.length && !draft.quote;
    // A retry must replay the original operation, even if the displayed question has changed.
    const matchQuestion = canAnswer && !asNewInstruction && !draft.key;
    const automaticReply = matchQuestion && single && question === draft.question && isOfferedAnswer(draft.text, single)
      ? workspaceReply(single, "answer")
      : undefined;
    const recipient = asNewInstruction ? undefined : (canAnswer && draft.recipient) || reply || automaticReply;
    if (!recipient && matchQuestion) {
      if (draft.question && question !== draft.question) {
        setError(changedQuestion);
        return;
      }
      if (pendingTargets.some((row) => isOfferedAnswer(draft.text, row))) {
        setError(selectQuestion);
        return;
      }
    }
    const startsConversation = !id && !conversation && (!draft.key || draft.newConversation);
    const submission: Draft = {
      text: draft.text,
      key: draft.key || crypto.randomUUID(),
      newConversation: startsConversation || undefined,
      conversationTurn: (!draft.key || draft.conversationTurn || draft.quote) ? true : undefined,
      question: asNewInstruction ? undefined : draft.question,
      recipient,
      files: draft.files,
      fromResult: draft.fromResult,
      quote: draft.quote,
      goal: draft.goal,
      permission: draft.permission,
    };
    const settings = submission.goal || submission.permission ? {
      ...(submission.goal && { verification_strategy: "goal" as const }),
      ...(submission.permission && { permission_level: submission.permission }),
    } : undefined;
    busy.current = true;
    update(submission);
    setSending(true);
    setError("");
    try {
      if (recipient) {
        await sendWorkspaceChoice(recipient, submission);
        if (readDraft(slot).key === submission.key)
          saveDraft(slot, { text: "", key: "" });
        if (alive.current) {
          setReply(null);
          setDraft(readDraft(baseSlot));
        }
        return;
      }
      const response = await api.mutate(
        id ? "submitHyperObjectiveInput" : "createHyperObjective",
        {
          ...(id && { path: { objective_id: id } }),
          ...(!id && conversation && { query: { conversation_id: conversation } }),
          ...(submission.newConversation && { query: { new_conversation: true } }),
          headers: { "Idempotency-Key": submission.key },
          body: {
            database_epoch: epoch,
            text: submission.text,
            ...(submission.conversationTurn && { interpretation: "conversation" }),
            ...(submission.quote && { reply_to: {
              message_id: submission.quote.message_id, excerpt: submission.quote.excerpt,
            } }),
            ...(!id && settings && { execution_settings: settings }),
            ...(id && submission.conversationTurn && settings && { new_task_settings: settings }),
            ...(submission.fromResult && { continue_from: submission.fromResult }),
            ...(submission.files?.length && {
              file_handoffs: submission.files.map((file) => ({
                path: file.path,
                producer_workspace_id: file.producer_workspace_id,
                recipient_workspace_id: file.recipient_workspace_id,
                ...(file.required_result?.trim() && {
                  required_result: file.required_result.trim(),
                }),
              })),
            }),
          },
        },
      );
      const accepted = record(response.data);
      if (accepted.turn_id && accepted.conversation_id && submission.conversationTurn) {
        const turn = text(accepted.turn_id);
        const chat = text(accepted.conversation_id);
        const remaining: Draft = { text: "", key: "", goal: submission.goal, permission: submission.permission,
          settingsTurn: settings ? turn : undefined };
        if (readDraft(slot).key === submission.key) {
          saveDraft(slot, !id && chat !== conversation ? { text: "", key: "" } : remaining);
          if (!id && chat !== conversation && settings) saveDraft(objectiveDraftSlot(scope, epoch, "", chat), remaining);
        }
        if (alive.current) {
          setDraft(remaining);
          setLatest(value => value + 1);
          acceptTurn?.(chat, turn);
        }
        return;
      }
      const identity = text(accepted.objective_id);
      if (!identity || !text(accepted.input_id) || (id && identity !== id))
        throw Error("Invalid objective receipt.");
      if (readDraft(slot).key === submission.key)
        saveDraft(slot, { text: "", key: "" });
      if (alive.current) {
        setDraft({ text: "", key: "" });
        if (!id) select(identity);
        else {
          clearFocus();
          setLatest((value) => value + 1);
        }
      }
    } catch (failure) {
      if (alive.current)
        setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      busy.current = false;
      if (alive.current) setSending(false);
    }
  }
  return (
    <Localized>
      <section
        className="chat-pane hyper-dialogue"
        aria-label={t("Objective conversation")}
      >
            <InputHistory
              id={id}
              conversation={conversation}
              unread={unread}
              unreadJump={unreadJump}
              watchTurn={watchTurn}
              openGoal={select}
              onNewObjective={(goal, turn) => {
                const saved = readDraft(baseSlot);
                if (saved.settingsTurn === turn) saveDraft(baseSlot, {
                  ...saved, goal: undefined, permission: undefined, settingsTurn: undefined,
                });
                select(goal);
              }}
              openNoticeObjective={openNoticeObjective}
              epoch={epoch}
              onLatest={latest}
              revision={revision}
              canSelectOriginal={canSend && acceptChoices && !sending && !confirming}
              focusedTargetRevision={focusedTargetRevision}
              onCurrentPage={setOnCurrentPage}
              currentCompletion={text(record(detail.completion).id)}
              settledObjective={detail}
              objectiveLoading={objectiveLoading}
              targets={hasPlan && targetPage.loaded && !targetPage.error ? targetPage.rows : undefined}
              partialTargets={!!cursor || !!targetPage.row.next_cursor || focus?.kind === "target"}
              liveUpdates={detail.id === id && detail.intent === "active" && detail.closure !== "completed"}
              reviewRequired={detail.review_required === true}
              workingWorkspaces={activity.working}
              focus={focus}
              pending={sending ? draft.text : undefined}
              pendingQuote={sending ? draft.quote : undefined}
              onQuote={canSend && !sending && !reply && !stopped ? takeQuote : undefined}
              quoteJump={quoteJump}
              routeQuote={quote => {
                if (!jumpQuote || (!focus && (quote.objective_id ?? "") === id)) return false;
                jumpQuote(quote);
                return true;
              }}
              leading={<>
                {focus && <button type="button" className="text-button hyper-notice-back" onClick={event => {
                  if (focus.kind === "input") {
                    const target = textarea.current || event.currentTarget.closest<HTMLElement>('[role="log"]');
                    target?.focus({ preventScroll: true });
                  }
                  clearFocus();
                }}>
                  <Glyph name="back" size={14} />{t("Show full conversation")}
                </button>}
                {focus?.kind === "target" && targetPage.loaded && !targetPage.error && !targetPage.rows.length &&
                  <p role="status">{t("This workspace choice is no longer available.")}</p>}
                {!id && !conversation && !sending && <div className="welcome">
                  <Glyph name="tower" size={42} />
                  <h1>{t("New conversation")}</h1>
                  <p>What would you like to discuss or work on?</p>
                </div>}
              </>}
              onContinue={canSend && !sending && !reply && !draft.files?.length ? continueResult : undefined}
            >
              {hasPlan && (targetPage.error || targetPage.rows.length > 0) ? (
                targetPage.error ? (
                  <QueryError
                    message={targetPage.error.message}
                    retry={targetPage.reload}
                  />
                ) : (
                  <>
                    <WorkspaceTargets
                      rows={targetPage.rows}
                      activities={activity.states}
                      enabled={
                        canSend &&
                        detail.intent === "active" &&
                        !detail.review_required &&
                        !sending &&
                        !confirming &&
                        !savingModel
                      }
                      choose={chooseReply}
                      confirm={(recipient, workspaceId) => void confirmWorkspace(recipient, workspaceId)}
                      confirmationError={confirmationError}
                      adoptionScope={{objective: id, epoch}}
                    />
                    {cursor || targetPage.row.next_cursor ? (
                      <div className="hyper-page-links">
                        {cursor && (
                          <Button
                            onClick={() =>
                              setPages({
                                revision,
                                cursors: cursors.slice(0, -1),
                              })
                            }
                          >
                            Previous page
                          </Button>
                        )}
                        {!!targetPage.row.next_cursor && (
                          <Button
                            onClick={() =>
                              setPages({
                                revision,
                                cursors: [
                                  ...cursors,
                                  text(targetPage.row.next_cursor),
                                ],
                              })
                            }
                          >
                            Next page
                          </Button>
                        )}
                      </div>
                    ) : null}
                  </>
                )
              ) : hasPlan && !targetPage.loaded ? (
                <p role="status" className="hyper-muted">{t("Loading…")}</p>
              ) : undefined}
            </InputHistory>
        {stopped ? (
          <StoppedObjective key={slot} base={baseSlot} slot={slot} draft={draft} reply={reply}
            error={error} resumeChat={resumeChat} />
        ) : <form
          className="composer-wrap"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          {error && (
            <div role="alert" className="hyper-read-error">
              <span>{t(error)}</span>
              {error === changedQuestion ? (
                <Button type="button" disabled={!canSend || sending} onClick={() => void submit(true)}>
                  Send as a new instruction
                </Button>
              ) : error !== selectQuestion && error !== unclearReceiverSettings && (
                <Button
                  type="submit"
                  disabled={!canSend || sending}
                  icon="refresh"
                >
                  Retry submission
                </Button>
              )}
            </div>
          )}
          <div className="composer hyper-composer">
            {draft.quote && !sending && !reply && (
              <QuotePreview quote={draft.quote} remove={() => update({ ...draft, quote: undefined, key: "" })} />
            )}
            {reply && (
              <div className="hyper-reply-scope">
                <Glyph name="folder" size={14} />
                <span>
                  {reply.action === "answer"
                    ? "Choosing workspace"
                    : "Looking up workspace"}
                </span>
                <strong data-no-i18n>{reply.outcome}</strong>
                <IconButton
                  icon="close"
                  label="Return to objective"
                  disabled={sending}
                  onClick={() => chooseReply(null)}
                />
              </div>
            )}
            {draft.fromResult && !reply && (
              <div className="hyper-reply-scope">
                <Glyph name="chat" size={14} />
                <span>{t("Continuing from a result")}</span>
                <strong data-no-i18n title={text(draft.fromResult.id)}>
                  {text(draft.fromResult.workspace_name)} · v{number(draft.fromResult.version)}
                </strong>
                <IconButton type="button" icon="close" label="Remove result reference" disabled={sending}
                  onClick={() => update({ ...draft, fromResult: undefined, key: "" })} />
              </div>
            )}
            {volatileDrafts.has(slot) && <p role="status" className="hyper-read-error">
              This draft is only saved in this window.
            </p>}
            <textarea
              ref={textarea}
              aria-label={t("Message HyperAgent")}
              placeholder={t(
                reply
                  ? reply.action === "answer"
                    ? "Candidate number, name or path"
                    : "Workspace name, ID or full path"
                  : "Message HyperAgent",
              )}
              rows={3}
              disabled={!canDraft || sending}
              value={composerText}
              onChange={(e) => {
                setError("");
                const value = e.target.value;
                const frozenQuestion = draft.text ? draft.question : question;
                update({
                  files: draft.files,
                  goal: draft.goal,
                  permission: draft.permission,
                  settingsTurn: draft.settingsTurn,
                  fromResult: draft.fromResult,
                  quote: draft.quote,
                  text: value,
                  key: "",
                  question: frozenQuestion,
                  recipient:
                    reply ||
                  (!draft.fromResult && !draft.quote && single &&
                    question === frozenQuestion &&
                    isOfferedAnswer(value, single)
                      ? workspaceReply(single, "answer")
                      : undefined),
                });
              }}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !isInputMethodKey(e.nativeEvent)
                ) {
                  e.preventDefault();
                  void submit();
                }
              }}
            />
            {!!draft.files?.length && !reply && (
              <FileHandoffEditor
                files={draft.files}
                disabled={sending || !canSend}
                change={(files) =>
                  update({ ...draft, files, recipient: undefined, key: "" })
                }
              />
            )}
            <div className="composer-toolbar">
              <div className="composer-context">
                {!reply && !draft.fromResult && (
                  <TaskSettings permission={draft.permission} goal={!!draft.goal} disabled={sending || !canSend}
                    onPermission={permission => update({ ...draft, key: "", permission, settingsTurn: undefined })}
                    onGoal={chooseGoal} />
                )}
                {draftSession && resumeChat && (
                  <IconButton type="button" icon="chat" label="Return to conversation" disabled={sending}
                    onClick={resumeChat} />
                )}
                {!reply && !draft.fromResult && id && !draft.text && !draft.files?.length && (
                  <IconButton type="button" icon="activity" label="Analyze workspace reports" disabled={sending || !canSend}
                    onClick={() => {
                      update({text:`/review ${t("Analyze the workspace reports")}`, key:""});
                      textarea.current?.focus();
                    }} />
                )}
                {!reply && !draft.fromResult && (
                  <IconButton
                    type="button"
                    icon="file"
                    label="Designate a file to deliver"
                    disabled={sending || !canSend}
                    onClick={() =>
                      update(
                        {
                          ...draft,
                          key: "",
                          recipient: undefined,
                          files: [
                            ...(draft.files || []),
                            {
                              key: crypto.randomUUID(),
                              producer_workspace_id: "",
                              recipient_workspace_id: "",
                              path: "",
                            },
                          ],
                        },
                      )
                    }
                  />
                )}
              </div>
              <div className="composer-actions">
                <CoordinatorModel onSaving={setSavingModel} />
                <IconButton
                  type="submit"
                  className="send-button"
                  icon="send"
                  label="Send message"
                  disabled={
                    !canSend ||
                    sending ||
                    confirming ||
                    savingModel ||
                    !hasInstruction ||
                    !completeFiles(draft.files || [])
                  }
                />
              </div>
            </div>
          </div>
        </form>}
      </section>
    </Localized>
  );
}
