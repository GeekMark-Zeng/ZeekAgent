import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { ActivityStatus } from "../conversation/ActivityStatus";
import { type MessageQuote } from "./ConversationQuotes";
import { ConversationTurn } from "./ConversationTurn";
import { CoordinationViewport, HyperMessage, UserInstruction } from "./CoordinationTranscript";
import { useLatestWorkspaceProgress } from "./LatestWorkspaceProgress";
import { useReadConversation } from "./use-read-conversation";
import { useTranscriptHistory } from "./use-transcript-history";
import { WorkspaceReplyContent, workspaceReplyProse } from "./WorkspaceReplyContent";

type Entry = { id: string; time: string; body: ReactNode };

function timeDividers(entries: Entry[]) {
  const dividers = new Map<string, string>();
  let previous: Date | undefined;
  for (const { id, time } of entries) {
    const instant = new Date(time);
    if (!Number.isFinite(instant.getTime())) continue;
    if (!previous || instant.getTime() - previous.getTime() >= 300_000 ||
      instant.toDateString() !== previous.toDateString()) dividers.set(id, time);
    previous = instant;
  }
  return dividers;
}

function ReadMessageGroup({ row, conversation, epoch, displayed }: {
  row: RecordValue; conversation: string; epoch: string; displayed: boolean;
}) {
  useReadConversation(conversation, text(row.objective_id), epoch, text(row.token), displayed);
  return null;
}

export function ConversationMessages({ conversation, objective, epoch, unread, unreadJump, watchTurn, onDelegated,
  sent, pending, pendingQuote, onQuote, sourceInput, quoteJump, actionsVisible, live, onFullConversation }: {
  conversation: string;
  objective: string;
  epoch: string;
  unread: RecordValue[];
  unreadJump?: { message_id: string };
  watchTurn?: string;
  onDelegated: (goal: string, turn: string) => void;
  sent: number;
  pending?: string;
  pendingQuote?: MessageQuote;
  onQuote?: (quote: MessageQuote) => void;
  sourceInput?: { id: string; revision: number };
  quoteJump?: MessageQuote;
  actionsVisible: boolean;
  live: boolean;
  onFullConversation?: () => void;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const [jump, setJump] = useState<MessageQuote>();
  const turns = useTranscriptHistory("listHyperConversationTurns", {
    path: { conversation_id: conversation }, query: { limit: 50 },
  }, !!conversation, epoch);
  const standalone = useTranscriptHistory("listHyperConversationInputs", {
    path: { conversation_id: conversation }, query: { limit: 30 },
  }, !!conversation, epoch);
  const original = useTranscriptHistory("listHyperObjectiveInputs", {
    path: { objective_id: objective }, query: { plan_view: "summary", limit: 30 },
  }, !!objective && !conversation && !sourceInput, epoch);
  const focusedInput = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: objective }, query: { plan_view: "summary", input_revision: sourceInput?.revision, limit: 1 },
  }, !!objective && !!sourceInput);
  const updates = useTranscriptHistory("listHyperNotifications", {
    query: { ...(conversation ? { conversation_id: conversation } : { objective_id: objective }),
      include_stage_previews: true, include_execution_summaries: true, limit: 48 },
  }, !!objective || !!conversation, epoch);
  const watching = watchTurn && turns.rows.find(row => row.id === watchTurn);
  const delegated = watching && watching.status === "delegated" ? text(watching.objective_id) : "";
  useEffect(() => {
    if (delegated && delegated !== objective) onDelegated(delegated, watchTurn!);
  }, [delegated, objective, watchTurn, onDelegated]);
  const lookup = jump ?? quoteJump;
  const progressId = lookup?.message_id.startsWith("progress-") ? lookup.message_id.slice(9) : "";
  const oldProgress = useQuery("listHyperTaskReports", {
    path: { task_id: lookup?.source_task_id || "" },
    query: { objective_id: lookup?.objective_id || objective, report_id: progressId, limit: 1 },
  }, !!progressId && !!lookup?.source_task_id);
  const progress = oldProgress.rows.find(row => row.id === progressId && row.kind === "progress");
  const currentProgress = useLatestWorkspaceProgress(objective, epoch, live).source;
  const entries: Entry[] = [];
  const linked = new Map<string, string>();
  const turnIds = new Set(turns.rows.map(row => text(row.id)));
  for (const row of [...turns.rows].reverse()) {
    const id = text(row.id);
    if (row.input_id) linked.set(text(row.input_id), id);
    entries.push({ id, time: text(row.created_at), body: <UserInstruction row={row} status="" /> });
    if (row.status !== "delegated") entries.push({ id: "reply-" + id,
      time: text(row.responded_at) || text(row.created_at), body: <ConversationTurn row={row} epoch={epoch} replyOnly /> });
  }
  const inputs = [...new Map([...standalone.rows, ...original.rows,
    ...focusedInput.rows.filter(row => row.id === sourceInput?.id)].map(row => [row.id, row])).values()];
  for (const row of [...inputs].reverse()) {
    const id = text(row.id);
    if (row.issuer_kind === "coordinator" || linked.has(id)) continue;
    entries.push({ id, time: text(row.created_at), body: <UserInstruction row={row} status="" source /> });
    const inquiry = record(row.inquiry);
    const plan = record(row.planning);
    const model = text(inquiry.model_ref || plan.model_ref);
    const modelName = model.slice(model.indexOf("/") + 1);
    const summary = text(inquiry.summary || record(inquiry.analysis).summary || plan.summary || record(plan.plan).summary);
    if (summary || inquiry.kind) entries.push({ id: "reply-" + id,
      time: text(inquiry.responded_at || plan.responded_at || row.created_at),
      body: <HyperMessage author="assistant" role="group" aria-label="HyperAgent" messageId={"reply-" + id}
        title={[modelName, text(plan.provider_name)].filter(Boolean).join(" · ") || undefined}>
        <InquiryMessage summary={summary} inquiry={inquiry} />
      </HyperMessage> });
  }
  const published = new Set<string>();
  for (const row of updates.rows) {
    if (row.state !== "recorded") continue;
    const sources = row.purpose === "stage" || row.purpose === "final" ? records(row.stage_previews)
      : row.purpose === "workspace_report" ? [record(row.source)] : [];
    const replies = sources.filter(source => {
      const fingerprint = text(source.id) || text(source.label);
      if (!fingerprint || published.has(fingerprint)) return false;
      if (source.kind !== "message" && !workspaceReplyProse(source.label)) return false;
      published.add(fingerprint);
      return true;
    });
    const outcomes = row.purpose === "execution_summary" ? records(row.execution_summary) : [];
    if (!replies.length && !outcomes.length && row.purpose !== "final") continue;
    const id = "notice-" + text(row.id);
    entries.push({ id, time: text(row.published_at), body: <HyperMessage author="assistant" messageId={id}>
      {outcomes.length > 0 && <ExecutionResultMessage outcomes={outcomes} />}
      {row.purpose === "final" && <p>{t("I’ve finished reviewing the work.")}</p>}
      {replies.map((source, index) => <WorkspaceReplyContent key={text(source.id) || index} source={source}
        fallback={text(source.label)} brief />)}
    </HyperMessage> });
  }
  for (const row of [progress, currentProgress]) {
    if (!row || row === currentProgress && currentProgress?.id === progress?.id) continue;
    const id = "progress-" + text(row.id);
    entries.push({ id, time: text(row.created_at), body: <HyperMessage author="assistant" messageId={id}>
      <WorkspaceReplyContent source={{}} fallback={text(row.excerpt || row.summary)} brief />
    </HyperMessage> });
  }
  entries.sort((a, b) => a.time.localeCompare(b.time));
  const visibleIds = new Set(entries.map(entry => entry.id));
  const sources = [turns, standalone, original, updates];
  const older = sources.filter(page => page.hasOlder);
  const loadingOlder = older.some(page => page.loadingOlder);
  const data = useMemo(() => [turns.rows, standalone.rows, original.rows, focusedInput.rows, updates.rows,
    progress, currentProgress], [turns.rows, standalone.rows, original.rows, focusedInput.rows, updates.rows,
    progress, currentProgress]);
  function findOlder(message: string) {
    if (message.startsWith("progress-")) return !oldProgress.loaded && !oldProgress.error && !!lookup?.source_task_id;
    const target = message.replace(/^reply-/, "");
    const search = target.startsWith("notice-") ? [updates] : turnIds.has(target) || target.startsWith("hturn_")
      ? [turns] : [turns, standalone, original];
    const available = search.filter(page => !page.error && !page.olderError);
    const next = available.find(page => page.hasOlder);
    if (next && !next.loadingOlder) void next.loadOlder();
    return !!next || available.some(page => page.loading);
  }
  function resolveAlias(message: string) {
    if (message.startsWith("delivery-")) return "notice-" + message.slice("delivery-".length);
    const reply = message.startsWith("reply-");
    const destination = linked.get(message.replace(/^reply-/, ""));
    return destination && !reply ? destination : message;
  }
  const errors = sources.filter(page => page.error);
  const loading = sources.some(page => page.loading) || focusedInput.loading;
  return <CoordinationViewport rows={[...turns.rows, ...inputs]} data={data} sent={sent} pending={!!pending}
    dividers={timeDividers(entries)} onQuote={onQuote} onJumpQuote={value => setJump({ ...value })}
    quoteJump={lookup} unreadJump={unreadJump} resolveQuoteAnchor={resolveAlias} findOlderQuote={findOlder}
    sourceId={sourceInput && resolveAlias(sourceInput.id)} navigateMessages={false}
    onUnavailableQuote={() => notice(t("Quoted message is unavailable in this conversation."))}>
    {sourceInput && onFullConversation && <button type="button" className="text-button hyper-notice-back"
      onClick={onFullConversation}><Glyph name="back" size={14} />{t("Show full conversation")}</button>}
    {!entries.length && !pending && loading && <p role="status" className="hyper-muted">{t("Loading…")}</p>}
    {!entries.length && !pending && !loading && !errors.length && <div className="welcome hyper-chat-welcome">
      <Glyph name="tower" size={36} />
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
    {entries.map(entry => <div className="hyper-chat-entry" key={entry.id}>{entry.body}</div>)}
    {pending && <UserInstruction row={{ text: pending, reply_to: pendingQuote }} status="" pending />}
    {unread.map(row => {
      const message = text(row.message_id);
      const activeNotice = actionsVisible && message.startsWith("notice-") && updates.rows.some(item =>
        item.id === message.slice(7) && item.semantic_revision === row.revision);
      return <ReadMessageGroup key={text(row.objective_id)} row={row} conversation={conversation} epoch={epoch}
        displayed={visibleIds.has(resolveAlias(message)) || activeNotice} />;
    })}
  </CoordinationViewport>;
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
  if (snapshot.closure === "completed") return <p>{t("I’ve finished reviewing the work.")}</p>;
  if (snapshot.intent === "stopped") return <p>{t("This objective was stopped.")}</p>;
  if (snapshot.intent === "paused") return <p>{t("The task is paused.")}</p>;
  return <p>{t("The task is still open.")}</p>;
}

function ExecutionResultMessage({ outcomes }: { outcomes: RecordValue[] }) {
  const t = useTranslation();
  const completed = outcomes.filter(row => row.status === "completed").length;
  const failed = outcomes.filter(row => row.status === "failed").length;
  const remaining = outcomes.length - completed - failed;
  if (completed === outcomes.length) return <p>{t(outcomes.length === 1
    ? "I’ve finished the task." : "I’ve finished all {count} tasks.").replace("{count}", String(completed))}</p>;
  return <p>{t("Here’s where things stand.")}{" "}
    {[
      [completed, "Completed {count}."], [failed, "Failed {count}."], [remaining, "{count} still need attention."],
    ].filter(([count]) => Number(count) > 0).map(([count, label]) => t(String(label)).replace("{count}", String(count)))
      .join(" ")}
  </p>;
}
