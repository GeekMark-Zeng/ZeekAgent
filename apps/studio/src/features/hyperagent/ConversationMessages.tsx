import { memo, useEffect, useMemo, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { instructionEntries } from "./ConversationInstruction";
import { conversationTimeline, type Entry } from "./coordination-timeline";
import { type MessageQuote } from "./ConversationQuotes";
import { ConversationTurn } from "./ConversationTurn";
import { CoordinationViewport, HyperMessage, UserInstruction } from "./CoordinationTranscript";
import { type OpenNoticeObjective } from "./coordination-notices";
import {
  completedDeliveries, CoordinationUpdate, executionTimeline, hasCoordinationUpdate, interruptedSummaries, isProgressNotice,
} from "./CoordinationUpdates";
import { DeliveryReceipt, UnacceptedDelivery } from "./DeliveryReceipt";
import { LatestWorkspaceProgress, useLatestWorkspaceProgress } from "./LatestWorkspaceProgress";
import { assessmentDigest } from "../../../../../packages/client-core/hyperagent/settled-workspace-report";
import { useReadConversation } from "./use-read-conversation";
import { useTranscriptHistory } from "./use-transcript-history";

function ReadMessageGroup({ row, conversation, epoch, anchor }: {
  row: RecordValue; conversation: string; epoch: string; anchor: string;
}) {
  useReadConversation(conversation, text(row.objective_id), epoch, text(row.token), anchor);
  return null;
}

export const ConversationMessages = memo(function ConversationMessages({
  conversation = "", objective, epoch, unread = [], unreadJump, watchTurn, onDelegated,
  sent, pending, pendingQuote, onQuote, sourceInput, quoteJump, detail = {}, openObjective, live = false,
  onFullConversation, workspaceChoices = [], revision = 0, canSelectOriginal = false }: {
  revision?: number;
  canSelectOriginal?: boolean;
  conversation?: string;
  objective: string;
  epoch: string;
  unread?: RecordValue[];
  unreadJump?: { message_id: string };
  watchTurn?: string;
  onDelegated?: (goal: string, turn: string) => void;
  sent: number;
  pending?: string;
  pendingQuote?: MessageQuote;
  onQuote?: (quote: MessageQuote) => void;
  sourceInput?: { id: string; revision: number };
  quoteJump?: MessageQuote;
  detail?: RecordValue;
  openObjective?: OpenNoticeObjective;
  workspaceChoices?: RecordValue[];
  live?: boolean;
  onFullConversation?: () => void;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const [jump, setJump] = useState<MessageQuote>();
  const turns = useTranscriptHistory("listHyperConversationTurns", {
    path: { conversation_id: conversation }, query: { include_receipts: true, limit: 50 },
  }, !!conversation, epoch);
  const standalone = useTranscriptHistory("listHyperConversationInputs", {
    path: { conversation_id: conversation }, query: { include_receipts: true, limit: 30 },
  }, !!conversation, epoch);
  const original = useTranscriptHistory("listHyperObjectiveInputs", {
    path: { objective_id: objective }, query: { plan_view: "summary", limit: 30 },
  }, !!objective && !conversation && !sourceInput, epoch);
  const focusedInput = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: objective }, query: { plan_view: "summary", input_revision: sourceInput?.revision, limit: 1 },
  }, !!objective && !!sourceInput);
  const updates = useTranscriptHistory("listHyperNotifications", {
    query: { ...(conversation ? { conversation_id: conversation } : { objective_id: objective }),
      include_stage_previews: true, include_execution_summaries: true, include_event_position: true, limit: 48 },
  }, !!objective || !!conversation, epoch);
  const watching = watchTurn && turns.rows.find(row => row.id === watchTurn);
  const delegated = watching && watching.status === "delegated" ? text(watching.objective_id) : "";
  useEffect(() => {
    if (delegated && delegated !== objective) onDelegated?.(delegated, watchTurn!);
  }, [delegated, objective, watchTurn, onDelegated]);
  const lookup = jump ?? quoteJump;
  const progressId = lookup?.message_id.startsWith("progress-") ? lookup.message_id.slice(9) : "";
  const previews = useLatestWorkspaceProgress(objective, epoch, live, updates.rows.some(isProgressNotice));
  const currentProgress = previews.source;
  const context = { objective, epoch, revision, live, canSelectOriginal };
  const items: Entry[] = [];
  const linked = new Map<string, string>();
  const aliases = new Map<string, string>();
  const turnIds = new Set(turns.rows.map(row => text(row.id)));
  const inputMap = new Map([...standalone.rows, ...original.rows,
    ...focusedInput.rows.filter(row => row.id === sourceInput?.id)].map(row => [text(row.id), row]));
  const inputs = [...inputMap.values()];
  function addInstruction(row: RecordValue, source: RecordValue, separate: boolean, latest: boolean) {
    const entries = instructionEntries(row, source, context, separate, latest);
    items.push(...entries);
    // Older quotes may address a plan bubble that now lives in the activity pane.
    if (entries.length === 1 && !entries[0].groupedReply && source.planning) {
      aliases.set("reply-" + text(row.input_id || row.id), text(row.id));
    }
  }
  for (const row of [...turns.rows].reverse()) {
    const id = text(row.id);
    const input = text(row.input_id);
    if (input) linked.set(input, id);
    if (row.status === "delegated") {
      addInstruction(row, inputMap.get(input) ?? row, false, row === turns.rows[0]);
    } else {
      items.push({ id, time: text(row.created_at), body: <UserInstruction row={row} status="" /> });
      items.push({ id: "reply-" + id, goal: text(row.objective_id), pending: row.status === "pending",
        time: text(row.responded_at) || text(row.created_at),
        body: <ConversationTurn row={row} epoch={epoch} replyOnly /> });
    }
  }
  for (const row of [...inputs].reverse()) {
    if (row.issuer_kind !== "coordinator" && !linked.has(text(row.id))) {
      addInstruction(row, row, true, row === inputs[0]);
    }
  }
  const completion = detail.id === objective ? record(detail.completion) : {};
  const deliveries = new Map(inputs.flatMap(row => records(row.completions)).map(row => [text(row.id), row]));
  const seen = new Map<string, string>();
  const duplicateRevisions = new Map<string, number>();
  const reports = new Map<string, { id: string; source: RecordValue }>();
  const events: Entry[] = [];
  const execution = useMemo(() => executionTimeline(updates.rows), [updates.rows]);
  const completed = useMemo(() => completedDeliveries(updates.rows), [updates.rows]);
  const interrupted = useMemo(() => interruptedSummaries(updates.rows), [updates.rows]);
  const deliveryLinks = new Map<string, RecordValue[]>();
  const notificationIds = new Set<string>();
  // A typed answer still needs a unique pending question. A confirmation button
  // already identifies one exact target and version, even in a batch.
  const choices = new Map(workspaceChoices.filter(item => item.id && item.objective_id === objective &&
    item.input_revision === revision).map(item => [text(item.id), item]));
  for (const row of updates.rows) {
    const goal = text(row.objective_id);
    if (!goal || !row.id || (!conversation && goal !== objective)) continue;
    notificationIds.add(text(row.id));
    if (row.purpose === "final" && row.state === "recorded") {
      const id = text(row.id);
      const receipt = deliveries.get(id) || (completion.id === id ? completion : row);
      deliveries.set(id, {
        ...receipt, objective_id: goal, semantic_revision: row.semantic_revision,
        source_count: row.source_count, stage_previews: row.stage_previews,
      });
      continue;
    }
    if (!hasCoordinationUpdate(row, goal)) continue;
    const id = "notice-" + text(row.id);
    if (isProgressNotice(row) && !previews.visible && lookup?.message_id !== id) continue;
    const failure = interrupted.get(text(row.id));
    if (failure) {
      aliases.set("notice-" + text(row.id), "notice-" + failure);
      continue;
    }
    const delivered = completed.get(text(row.id));
    if (delivered) {
      const id = text(delivered.id);
      aliases.set("notice-" + text(row.id), "delivery-" + id);
      deliveryLinks.set(id, records(row.execution_summary));
      continue;
    }
    if (row.purpose === "workspace_report" || isProgressNotice(row)) {
      const source = record(row.source);
      if (source.id) {
        const key = JSON.stringify([goal, source.task_id, source.run_id, source.generation,
          row.purpose, source.report_kind, source.id, source.version, source.digest || source.label]);
        const previous = seen.get(key);
        if (previous) {
          aliases.set(id, previous);
          duplicateRevisions.set(id, number(row.semantic_revision));
          continue;
        }
        seen.set(key, id);
        const address = JSON.stringify([goal, source.id]);
        if (!reports.has(address)) reports.set(address, { id, source });
      }
    }
    const choice = canSelectOriginal && goal === objective && row.purpose === "workspace_choice"
      ? choices.get(text(record(row.source).id)) : undefined;
    events.push({ id, goal, revision: number(row.semantic_revision), time: text(row.published_at),
      body: <CoordinationUpdate row={row} epoch={epoch} openObjective={openObjective}
        choice={choice} batch={workspaceChoices.length > 1} {...execution(row, detail)} /> });
  }
  // Notifications arrive newest first, including ties within one transaction.
  items.push(...events.reverse());
  for (const [id, receipt] of deliveries) {
    const goal = text(receipt.objective_id) || objective;
    items.push({ id: "delivery-" + id, goal, revision: number(receipt.semantic_revision),
      time: text(receipt.published_at), body: <DeliveryReceipt receipt={receipt} conversational links={deliveryLinks.get(id)}
        current={goal === objective && completion.id === id} completion={completion} lookupEpoch={epoch} /> });
  }
  const quoted = reports.get(JSON.stringify([lookup?.objective_id || objective, progressId]));
  if (quoted && (!lookup?.source_task_id || lookup.source_task_id === quoted.source.task_id)) {
    aliases.set("progress-" + progressId, quoted.id);
  }
  // A legacy preview link may already be represented by a loaded notice.
  // Fetch its report only if there is no durable anchor on this page.
  const oldProgress = useQuery("listHyperTaskReports", {
    path: { task_id: lookup?.source_task_id || "" },
    query: { objective_id: lookup?.objective_id || objective, report_id: progressId, limit: 1 },
  }, !!progressId && !!lookup?.source_task_id && !updates.loading && !previews.loading &&
    !aliases.has("progress-" + progressId));
  const progress = oldProgress.rows.find(row => row.id === progressId && row.kind === "progress");
  for (const row of [progress, currentProgress]) {
    if (!row || row === currentProgress && currentProgress?.id === progress?.id) continue;
    const id = "progress-" + text(row.id);
    const goal = row === progress ? lookup?.objective_id || objective : objective;
    const event = reports.get(JSON.stringify([goal, row.id]));
    if (event && ["task_id", "run_id", "generation", "version", "digest"].every(field =>
      !row[field] || !event.source[field] || event.source[field] === row[field])) continue;
    items.push({ id, time: text(row.created_at), body: <LatestWorkspaceProgress source={row} /> });
  }
  const rejected = detail.id === objective && !detail.review_required && !!assessmentDigest(detail);
  const { entries, dividers, visibleIds } = conversationTimeline(items);
  const sources = [turns, standalone, original, updates];
  const older = sources.filter(page => page.hasOlder);
  const loadingOlder = older.some(page => page.loadingOlder);
  const data = useMemo(() => [turns.rows, standalone.rows, original.rows, focusedInput.rows, updates.rows,
    progress, currentProgress], [turns.rows, standalone.rows, original.rows, focusedInput.rows, updates.rows,
    progress, currentProgress]);
  function findOlder(message: string) {
    if (message.startsWith("progress-")) return previews.loading || updates.loading ||
      !oldProgress.loaded && !oldProgress.error && !!lookup?.source_task_id;
    const target = message.replace(/^reply-/, "");
    const notification = notificationIds.has(target) || /^(?:notice[-_]|delivery-)/.test(target);
    if (previews.loading && notification) return true;
    const search = notification ? [updates] : turnIds.has(target) || target.startsWith("hturn_")
      ? [turns] : [turns, standalone, original];
    const available = search.filter(page => !page.error && !page.olderError);
    const next = available.find(page => page.hasOlder);
    if (next && !next.loadingOlder) void next.loadOlder();
    return !!next || available.some(page => page.loading);
  }
  function resolveAlias(message: string) {
    // Native unread markers use the stored ID. Quotes and legacy markers may
    // already have the transcript prefix. Resolve only notices on this page.
    if (!visibleIds.has(message) && notificationIds.has(message)) message = "notice-" + message;
    if (aliases.has(message)) return aliases.get(message)!;
    if (message.startsWith("notice-") && deliveries.has(message.slice(7))) return "delivery-" + message.slice(7);
    const reply = message.startsWith("reply-");
    const destination = linked.get(message.replace(/^reply-/, ""));
    return destination && !reply ? destination : message;
  }
  const errors = sources.filter(page => page.error);
  const loading = sources.some(page => page.loading) || focusedInput.loading;
  const workspaceChoice = workspaceChoices.length === 1 ? workspaceChoices[0] : undefined;
  const candidates = records(workspaceChoice?.candidates);
  const choiceVisible = workspaceChoice && updates.rows.some(row => row.objective_id === objective &&
    row.state === "pending" && row.purpose === "workspace_choice" && record(row.source).id === workspaceChoice.id);
  return <CoordinationViewport rows={[...turns.rows, ...inputs]} data={data} sent={sent} pending={!!pending}
    dividers={dividers} onQuote={onQuote} onJumpQuote={value => setJump({ ...value })}
    quoteJump={lookup} unreadJump={unreadJump} resolveQuoteAnchor={resolveAlias} findOlderQuote={findOlder}
    sourceId={sourceInput && resolveAlias(sourceInput.id)} navigateMessages={false}
    onUnavailableQuote={() => notice(t("Quoted message is unavailable in this conversation."))}>
    {sourceInput && onFullConversation && <button type="button" className="text-button hyper-notice-back"
      onClick={onFullConversation}><Glyph name="back" size={14} />{t("Show full conversation")}</button>}
    {!entries.length && !pending && loading && <p role="status" className="hyper-muted">{t("Loading…")}</p>}
    {!entries.length && !rejected && !pending && !loading && !errors.length &&
      <div className="welcome hyper-chat-welcome">
        <Glyph name="hyperAgent" size={36} />
        <h1>{t("New conversation")}</h1>
        <p>{t("What would you like to discuss or work on?")}</p>
      </div>}
    {sourceInput && focusedInput.loaded && !focusedInput.error && !visibleIds.has(resolveAlias(sourceInput.id)) &&
      <p role="status">{t("Original coordination request unavailable.")}</p>}
    {errors.length > 0 && <div className="hyper-read-error" role="alert">
      <span>{errors[0].error?.message}</span>
      <button type="button" className="text-button" onClick={() => {
        void Promise.allSettled(errors.map(page => page.reload()));
      }}>{t("Retry")}</button>
    </div>}
    {older.length > 0 && <button type="button" className="text-button hyper-chat-older" disabled={loadingOlder}
      onClick={() => older.forEach(page => void page.loadOlder())}>
      {t(loadingOlder ? "Loading…" : "Load older messages")}
    </button>}
    {older.some(page => page.olderError) && <p role="status">{t("Could not load older messages. Try again.")}</p>}
    {entries.map(entry => <div className="hyper-chat-entry" data-instant={entry.time || undefined} key={entry.id}>
      {entry.body}
    </div>)}
    {rejected && <UnacceptedDelivery objective={detail} />}
    {workspaceChoice && openObjective && !choiceVisible && candidates.length > 0 &&
      <button type="button" className="text-button hyper-reply-link hyper-pending-choice"
        onClick={() => openObjective(objective, { kind: "target", id: text(workspaceChoice.id) })}>
        <Glyph name="folder" size={14} />{t("Choose a workspace")}
        {candidates.length === 1 && <span data-no-i18n title={text(candidates[0].root_path)}>
          {text(candidates[0].root_path)}
        </span>}
      </button>}
    {pending && <UserInstruction row={{ text: pending, reply_to: pendingQuote }} status="" pending />}
    {unread.map(row => {
      const message = text(row.message_id);
      const anchor = resolveAlias(message);
      const shown = visibleIds.get(anchor);
      const revision = duplicateRevisions.get(notificationIds.has(message) ? "notice-" + message : message)
        ?? shown?.revision;
      const matches = !!shown && !shown.pending && (!shown.goal || shown.goal === row.objective_id) &&
        (revision === undefined || revision === row.revision);
      return matches && <ReadMessageGroup key={text(row.token)} row={row} conversation={conversation}
        epoch={epoch} anchor={anchor} />;
    })}
  </CoordinationViewport>;
});
