import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import type { NoticeFocus } from "./coordination-notices";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { useComposerHeight } from "../conversation/use-composer-height";
import { goalCommand } from "../conversation/goal-command";
import { harnessCommand, harnessMode, simUnavailable, type HarnessMode } from "../shared/harness-mode";
import { isInputMethodKey } from "../shared/input-method";
import { CopyTextButton } from "../shared/CopyTextButton";
import { CoordinatorModel } from "./CoordinatorModel";
import { QuotePreview, readMessageQuote, type MessageQuote } from "./ConversationQuotes";
import { ConversationMessages } from "./ConversationMessages";
import {
  completeFiles,
  FileHandoffEditor,
  fileDrafts,
  type FileDraft,
} from "./FileHandoffs";
import { defaultTaskPermission, TaskSettings, taskPermission, type TaskPermission } from "./TaskSettings";
import {
  isOfferedAnswer,
  resolveWorkspaceChoice,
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
  harness?: HarnessMode;
  permission?: TaskPermission;
  settingsTurn?: string;
};
const volatileDrafts = new Map<string, Draft>();
const selectQuestion = "Choose which question to answer.";
const changedQuestion =
  "The workspace choices changed while you were typing. Choose a current question or send a new instruction.";
const unclearReceiverSettings = "Choose one explicit setting for the addressed work item.";

// A known objective owns the same draft and viewport before and after its chat ID resolves.
export function objectiveDraftSlot(scope: string, epoch: string, id: string, conversation: string, session = "") {
  return JSON.stringify([
    "zeek-hyper-draft", scope, epoch, id,
    ...(!id && conversation ? ["conversation", conversation] : []),
    ...(session ? [session] : []),
  ]);
}

function resultReference(source: RecordValue): RecordValue {
  const fields = ["id", "kind", "version", "digest", "workspace_id", "workspace_name",
    "task_id", "session_id", "run_id", "generation"];
  return Object.fromEntries(fields.map((name) => [name, source[name]]));
}

function newDraft(): Draft {
  return { text: "", key: "", permission: defaultTaskPermission };
}

function readDraft(slot: string): Draft {
  const active = volatileDrafts.get(slot);
  if (active) return active;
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
          harness: harnessMode(value.harness),
          // A previously saved draft or retry without a grant must keep its original scope.
          permission: taskPermission(value.permission),
          settingsTurn: text(value.settingsTurn) || undefined,
          fromResult: value.fromResult ? resultReference(record(value.fromResult)) : undefined,
          quote: readMessageQuote(value.quote),
        }
      : newDraft();
  } catch {
    return newDraft();
  }
}

function saveDraft(slot: string, value: Draft) {
  const hasContent = Boolean(value.text || value.files?.length || value.fromResult || value.quote ||
    value.harness || value.goal || value.permission !== defaultTaskPermission);
  try {
    if (hasContent) localStorage.setItem(slot, JSON.stringify(value));
    else localStorage.removeItem(slot);
    volatileDrafts.delete(slot);
  } catch {
    if (hasContent) volatileDrafts.set(slot, value);
    else volatileDrafts.delete(slot);
  }
}

function RelatedDraft({ draft }: { draft: Draft }) {
  const t = useTranslation();
  const source = draft.fromResult;
  const recipient = draft.recipient;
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

function StoppedObjective({ slot, draft, error, resumeChat }: {
  slot: string; draft: Draft; error: string; resumeChat?: () => void;
}) {
  const t = useTranslation();
  const [saved] = useState(() => {
    // Discover scoped reply keys once. Read values only for this service, database and objective.
    const prefix = "[" + JSON.stringify(slot) + ",";
    const keys = new Set<string>();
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
      <RelatedDraft draft={draft} />
      {saved.map(key => <RelatedDraft key={key} draft={readDraft(key)} />)}
      {resumeChat && <Button type="button" icon="chat" onClick={resumeChat}>Return to conversation</Button>}
    </footer>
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
  select,
  focus,
  clearFocus,
  quoteJump,
  continueSource,
  clearContinueSource,
}: {
  id: string;
  conversation?: string;
  unread?: RecordValue[];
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
  select: (id: string, focus?: NoticeFocus) => void;
  focus?: NoticeFocus;
  clearFocus: () => void;
  quoteJump?: MessageQuote;
  continueSource?: RecordValue;
  clearContinueSource?: () => void;
}) {
  const { api, notice } = useClient();
  const t = useTranslation();
  const canSend = canDraft && coordinationEnabled;
  const slot = objectiveDraftSlot(scope, epoch, id, conversation, draftSession);
  const sessionPrompt = draftSession
    ? t("Start a new task in session {session}:").replace("{session}", draftSession)
    : "";
  const [draft, setDraft] = useState(() => {
    const saved = readDraft(slot);
    return sessionPrompt && !saved.text ? { ...saved, text: sessionPrompt + " " } : saved;
  });
  const hasInstruction = !!draft.text.trim() && draft.text.trim() !== sessionPrompt;
  const modes = useQuery("getServiceSettings", {}).row.available_harness_modes;
  const sim = !Array.isArray(modes) || modes.includes("sim");
  const modeCommand = !draft.key && !draft.fromResult ? harnessCommand(draft.text) : undefined;
  const selectedMode = modeCommand?.mode ?? draft.harness;
  const [sending, setSending] = useState(false);
  const composerText = sending ? "" : draft.text;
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
  const targetOptions = {
    path: { objective_id: id },
    query: {
      input_revision: Number(revision),
      limit: 20,
    },
  };
  const targetPage = useQuery(
    "listHyperTargetResolutions",
    targetOptions,
    hasPlan,
  );
  const targetKey = api.key("listHyperTargetResolutions", targetOptions);
  useEffect(() => {
    if (hasPlan)
      return () => api.evict("listHyperTargetResolutions", targetOptions);
  }, [api, hasPlan, targetKey]);
  const acceptChoices =
    hasPlan && detail.intent === "active" && !detail.review_required;
  const pendingTargets =
    acceptChoices
      ? targetPage.rows.filter((row) => row.state !== "registered" && !row.existing_task_required)
      : [];
  const single =
    !targetPage.row.next_cursor && pendingTargets.length === 1
      ? pendingTargets[0]
      : undefined;
  const question = single
    ? JSON.stringify([single.id, single.version])
    : undefined;
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, [slot]);
  const update = useCallback((value: Draft) => {
    setDraft(value);
    saveDraft(slot, value);
  }, [slot]);
  function continueResult(source: RecordValue) {
    if (busy.current || draft.files?.length) return;
    setError("");
    update({ ...draft, fromResult: resultReference(source), recipient: undefined, question: undefined, key: "" });
    textarea.current?.focus();
  }
  useEffect(() => {
    if (!continueSource || !canSend || busy.current) return;
    continueResult(continueSource);
    clearContinueSource?.();
  }, [continueSource, canSend, sending]);
  // Keep typing local to the composer. A quote must still merge with the latest committed draft.
  const currentDraft = useRef(draft);
  useLayoutEffect(() => { currentDraft.current = draft; }, [draft]);
  const takeQuote = useCallback((quote: MessageQuote) => {
    if (busy.current) return;
    setError("");
    update({ ...currentDraft.current, quote, recipient: undefined, question: undefined, key: "" });
    textarea.current?.focus();
  }, [update, textarea]);
  const showConversation = useCallback(() => {
    clearFocus();
    textarea.current?.focus({ preventScroll: true });
  }, [clearFocus, textarea]);
  const followDelegation = useCallback((goal: string, turn: string) => {
    const saved = readDraft(slot);
    if (saved.settingsTurn === turn) saveDraft(slot, {
      ...saved, goal: undefined, harness: undefined, permission: defaultTaskPermission, settingsTurn: undefined,
    });
    select(goal);
  }, [select, slot]);
  function chooseGoal(enabled: boolean, text = draft.text) {
    update({ ...draft, text, key: "", goal: enabled || undefined, settingsTurn: undefined });
    setError("");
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
    if (modeCommand?.only) {
      if (modeCommand.mode === "sim" && !sim) {
        notice(t(simUnavailable));
        return;
      }
      update({ ...draft, key: "", text: "", harness: modeCommand.mode, settingsTurn: undefined });
      setError("");
      textarea.current?.focus();
      return;
    }
    const command = goalCommand(draft.text);
    if (command && !draft.fromResult) {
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
    if (selectedMode === "sim" && !sim && !draft.fromResult) {
      notice(t(simUnavailable));
      return;
    }
    const canAnswer = !draft.fromResult && !draft.files?.length && !draft.quote;
    // A retry must replay the original operation, even if the displayed question has changed.
    const matchQuestion = canAnswer && !asNewInstruction && !draft.key;
    const automaticReply = matchQuestion && single && question === draft.question && isOfferedAnswer(draft.text, single)
      ? workspaceReply(single, "answer")
      : undefined;
    const recipient = asNewInstruction ? undefined : (canAnswer && draft.recipient) || automaticReply;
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
      text: modeCommand?.text ?? draft.text,
      harness: selectedMode,
      key: draft.key || crypto.randomUUID(),
      newConversation: startsConversation || undefined,
      conversationTurn: (!draft.key || draft.conversationTurn || draft.quote) ? true : undefined,
      question: asNewInstruction ? undefined : draft.question,
      recipient,
      files: draft.files,
      fromResult: draft.fromResult,
      quote: draft.quote,
      goal: draft.goal,
      permission: draft.fromResult && !draft.key ? undefined : draft.permission,
    };
    const nextMode = submission.fromResult ? undefined : submission.harness;
    const settings = submission.goal || submission.permission || nextMode ? {
      ...(nextMode && { harness_mode: nextMode }),
      ...(submission.goal && { verification_strategy: "goal" as const }),
      ...(submission.permission && { permission_level: submission.permission }),
    } : undefined;
    busy.current = true;
    update(submission);
    setSending(true);
    setError("");
    try {
      if (recipient) {
        await resolveWorkspaceChoice(api, id, epoch, recipient, submission.text, submission.key);
        if (readDraft(slot).key === submission.key)
          saveDraft(slot, { ...newDraft(), harness: submission.harness });
        if (alive.current) setDraft(readDraft(slot));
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
        const remaining: Draft = {
          text: "", key: "", goal: submission.goal, harness: submission.harness,
          permission: submission.fromResult ? draft.permission : submission.permission,
          settingsTurn: submission.fromResult ? undefined : turn,
        };
        if (readDraft(slot).key === submission.key) {
          saveDraft(slot, !id && chat !== conversation ? newDraft() : remaining);
          if (!id && chat !== conversation) saveDraft(objectiveDraftSlot(scope, epoch, "", chat), remaining);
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
      const remaining = { ...newDraft(), harness: id || submission.fromResult ? submission.harness : undefined };
      if (readDraft(slot).key === submission.key)
        saveDraft(slot, remaining);
      if (alive.current) {
        setDraft(remaining);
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
        <ConversationMessages
          conversation={conversation}
          objective={id}
          epoch={epoch}
          unread={unread}
          unreadJump={unreadJump}
          watchTurn={watchTurn}
          onDelegated={followDelegation}
          sent={latest}
          pending={sending ? draft.text : undefined}
          pendingQuote={sending ? draft.quote : undefined}
          onQuote={canSend && !sending && !stopped ? takeQuote : undefined}
          sourceInput={focus?.kind === "input" ? focus : undefined}
          onFullConversation={showConversation}
          quoteJump={quoteJump}
          detail={detail}
          openObjective={select}
          workspaceChoices={targetPage.loaded && !targetPage.error && !targetPage.row.next_cursor
            ? pendingTargets : undefined}
          revision={revision}
          canSelectOriginal={acceptChoices && canSend && !sending}
          live={!!id && detail.id === id && detail.intent === "active" && detail.closure !== "completed" &&
            !detail.review_required}
        />
        {stopped ? (
          <StoppedObjective key={slot} slot={slot} draft={draft}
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
            {draft.quote && !sending && (
              <QuotePreview quote={draft.quote} remove={() => update({ ...draft, quote: undefined, key: "" })} />
            )}
            {draft.fromResult && (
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
              placeholder={t("Message HyperAgent")}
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
                  harness: draft.harness,
                  permission: draft.permission,
                  settingsTurn: draft.settingsTurn,
                  fromResult: draft.fromResult,
                  quote: draft.quote,
                  text: value,
                  key: "",
                  question: frozenQuestion,
                  recipient:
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
            {!!draft.files?.length && (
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
                {!draft.fromResult && (
                  <TaskSettings permission={draft.permission} goal={!!draft.goal} disabled={sending || !canSend}
                  mode={selectedMode} sim={sim}
                  onMode={harness => update({ ...draft, key:"", harness, text: modeCommand?.text ?? draft.text,
                    settingsTurn: undefined })}
                    onPermission={permission => update({ ...draft, key: "", permission, settingsTurn: undefined })}
                    onGoal={chooseGoal} />
                )}
                {draftSession && resumeChat && (
                  <IconButton type="button" icon="chat" label="Return to conversation" disabled={sending}
                    onClick={resumeChat} />
                )}
                {!draft.fromResult && id && !draft.text && !draft.files?.length && (
                  <IconButton type="button" icon="activity" label="Analyze workspace reports" disabled={sending || !canSend}
                    onClick={() => {
                      update({ ...draft, text: `/review ${t("Analyze the workspace reports")}`, key: "" });
                      textarea.current?.focus();
                    }} />
                )}
                {!draft.fromResult && (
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
