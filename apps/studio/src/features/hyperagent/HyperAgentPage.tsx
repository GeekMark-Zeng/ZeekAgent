import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore,
  type ComponentProps, type ReactNode } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { serviceScope } from "../../../../../packages/client-core/service-scope";
import { interruptedConnection, resourceUnavailable } from "../../../../../packages/client-core/resource-errors";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { ResizableInspector } from "../shared/ResizableInspector";
import { OverlaySuspended } from "../shared/overlay-suspension";
import { HyperAgentDirectory } from "./HyperAgentDirectory";
import { DispatchSettings } from "./DispatchSettings";
import { ExecutionCapacity } from "./ExecutionCapacity";
import { CoordinationBasis } from "./CoordinationContext";
import { RestoreReview } from "./RestoreReview";
import { StartupRecoveryNotice } from "./StartupRecoveryNotice";
import { DeliveryChecklist } from "./DeliveryChecklist";
import { SynthesisCard } from "./DeliveryCards";
import { ObjectiveConversation, objectiveDraftSlot } from "./ObjectiveConversation";
import { QueryError } from "./QueryError";
import {
  ObjectiveStatusDrawer,
  useObjectiveLayout,
} from "./ObjectiveStatusDrawer";
import { ObjectiveHistory } from "./ObjectiveHistory";
import { ObjectiveRecords } from "./ObjectiveRecords";
import { ConversationDrawer, ConversationNavigation } from "./ConversationNavigation";
import { chatKey, readLocation, rememberLocation } from "./conversation-location";
import { executionOnly, objectiveStatus } from "./objective-status";
import { assessmentDigest } from "../../../../../packages/client-core/hyperagent/settled-workspace-report";
import { AssignmentNavigation, type AssignmentSelection } from "./assignment-navigation";
import { CoordinationAttention } from "./CoordinationAttention";
import { compactRequirement } from "../../../../../packages/client-core/hyperagent/requirement-text";
import { WorkspaceActivity, type ActivitySelection } from "./WorkspaceActivity";
import { taskDetailOptions } from "./use-task-detail";
import type { NoticeFocus } from "./coordination-notices";
import "./objectives.css";
import "./coordination-console.css";
import "./coordination-review.css";
import "./delivery-cards.css";
import "./work-item-cards.css";
import "./technical-details.css";
import "./conversations.css";

function CoordinatorHeading({ children }: { children?: ReactNode }) {
  return <div className="page-breadcrumb hyper-objective-heading">
    <div className="breadcrumb hyper-breadcrumb">
      <Glyph name="hyperAgent" />
      <strong>HyperAgent</strong>
      {children}
    </div>
  </div>;
}

function ObjectiveStatus({
  detail,
  loading,
  epoch,
  dispatchEnabled,
  enabled,
  capacity,
  openObjective,
  continueFrom,
}: {
  detail: RecordValue;
  loading: boolean;
  epoch: string;
  dispatchEnabled: boolean;
  enabled: boolean;
  capacity: unknown;
  openObjective: (id: string, focus: NoticeFocus) => void;
  continueFrom: (source: RecordValue) => void;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const [pending, setPending] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  const [error, setError] = useState("");
  const intent = text(detail.intent);
  const status = objectiveStatus(detail, "detail");
  const canControl = !detail.review_required || detail.has_reviewed_tasks === true;
  type Control =
    "pauseHyperObjective" | "stopHyperObjective" | "resumeHyperObjective";
  const request = useRef<{
    operation: Control;
    version: number;
    key: string;
  } | null>(null);
  async function control(operation: Control) {
    if (pending) return;
    const version = number(detail.version);
    if (
      request.current?.operation !== operation ||
      request.current.version !== version
    )
      request.current = { operation, version, key: crypto.randomUUID() };
    setPending(true);
    setError("");
    try {
      await api.mutate(operation, {
        path: { objective_id: text(detail.id) },
        query: { plan_view: "summary" },
        body: { database_epoch: epoch },
        headers: {
          ...versionHeaders(detail),
          "Idempotency-Key": request.current.key,
        },
      });
      setConfirmStop(false);
      request.current = null;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setPending(false);
    }
  }
  return (
    <Localized>
      <div className="hyper-inspector">
        <header className="hyper-inspector-heading">
          <Glyph name="goal" size={17} />
          <h2>Objective status</h2>
        </header>
        {loading ? (
          <p className="hyper-objective-loading" role="status">
            <Glyph name="refresh" className="hyper-spinning" size={15} />
            {t("Loading objective…")}
          </p>
        ) : !detail.id ? (
          <p className="hyper-muted">Submit an objective to see its status.</p>
        ) : (
          <>
            <h3 className="hyper-goal-name" data-no-i18n title={text(detail.title)}>
              {compactRequirement(text(detail.title))}
            </h3>
            <p className="hyper-state" data-tone={status.tone}>
              <Glyph size={14} name={status.icon} />
              {t(status.label).replace("{count}", String(number(detail.unassigned_required)))}
            </p>
            {intent !== "stopped" && (
              <div className="hyper-controls">
                {intent === "paused" && canControl ? (
                  <Button
                    icon="play"
                    iconOnly={false}
                    disabled={pending || !enabled}
                    onClick={() => void control("resumeHyperObjective")}
                  >
                    {detail.review_required ? t("Resume reviewed work items") : t("Resume coordination")}
                  </Button>
                ) : (
                  intent === "active" && canControl && (
                    <Button
                      icon="pause"
                      iconOnly={false}
                      disabled={pending}
                      onClick={() => void control("pauseHyperObjective")}
                    >
                      {detail.review_required ? t("Pause reviewed work items") : t("Pause coordination")}
                    </Button>
                  )
                )}
                <Button
                  icon="stop"
                  iconOnly={false}
                  danger={confirmStop}
                  disabled={pending}
                  onClick={() =>
                    confirmStop
                      ? void control("stopHyperObjective")
                      : setConfirmStop(true)
                  }
                >
                  {confirmStop ? "Confirm stop" : "Stop objective"}
                </Button>
                {confirmStop && (
                  <Button onClick={() => setConfirmStop(false)}>Cancel</Button>
                )}
              </div>
            )}
            <CoordinationAttention goal={text(detail.id)} openObjective={openObjective} />
            {!!detail.restore_id && <RestoreReview key={text(detail.restore_id)}
              goal={detail} epoch={epoch} enabled={enabled} />}
            {!executionOnly(detail) && <DeliveryChecklist
              goal={text(detail.id)}
              initiallyOpen={detail.closure !== "completed" && !assessmentDigest(detail)}
              settled={!!assessmentDigest(detail)}
              revision={`${number(detail.input_revision)}:${number(detail.requirements_revision)}`}
            />}
            <ObjectiveRecords objective={detail} epoch={epoch} continueFrom={continueFrom} />
            <details className="hyper-card hyper-disclosure-card hyper-objective-technical">
              <summary>
                <Glyph name="cpu" size={16} />{t("Technical details")}
                <Glyph name="chevron" size={13} className="hyper-disclosure-caret" />
              </summary>
              <div className="hyper-technical-body">
                <dl className="hyper-goal-metrics">
                  <div>
                    <dt><Glyph name="checklist" size={15} />{t("Work items")}</dt>
                    <dd>{number(detail.work_item_count)}</dd>
                  </div>
                  <div>
                    <dt><Glyph name="person" size={15} />{t("Unassigned requirements")}</dt>
                    <dd>{number(detail.unassigned_required)}</dd>
                  </div>
                </dl>
                <ExecutionCapacity snapshot={capacity} />
                {!!detail.synthesis && <SynthesisCard decision={record(detail.synthesis)} />}
                <CoordinationBasis key={text(detail.id) + ":context"} goal={text(detail.id)}
                  epoch={number(detail.context_epoch)} />
              </div>
            </details>
            {enabled && !dispatchEnabled && intent !== "stopped" && (
              <p className="hyper-dispatch-note">
                Workspace dispatch is disabled.
              </p>
            )}
            {error && (
              <p role="alert" className="hyper-read-error">
                {error}
              </p>
            )}
          </>
        )}
      </div>
    </Localized>
  );
}

type ActivityEntry = { initial: ActivitySelection | null };

// Keep local inspection in the side pane. The transcript, composer and chat
// list keep their mounted elements when a user moves through work items.
function ConversationLayout({ entry, panel, compact, drawer, setDrawer, delivery, children }: {
  entry: ActivityEntry;
  panel: Omit<ComponentProps<typeof WorkspaceActivity>, "selected" | "select">;
  compact: boolean | null;
  drawer: boolean;
  setDrawer: (visible: boolean) => void;
  delivery: (receipt: string, revision: number) => void;
  children: ReactNode;
}) {
  const [inspection, setInspection] = useState<{ entry: ActivityEntry; item: ActivitySelection | null }>();
  const { api, connected } = useClient();
  // A new conversation or an explicit destination supersedes even a local
  // selection made on an earlier visit to the same objective.
  const selected = inspection?.entry === entry ? inspection.item : entry.initial;
  const select = useCallback((item: ActivitySelection | null) => {
    // Start the exact read on activation, while React is switching panels.
    // The mounted view subscribes to the same in-flight request.
    if (connected && item?.kind === "task") {
      void api.read("getHyperTask", taskDetailOptions(item)).catch(() => {});
    }
    setInspection({ entry, item });
  }, [api, connected, entry]);
  const open = useCallback((item: AssignmentSelection) => {
    select({ kind: "task", id: item.id, goal: panel.objective, title: item.outcome });
    if (compact) setDrawer(true);
  }, [select, compact, setDrawer, panel.objective]);
  const activity = <WorkspaceActivity {...panel} selected={selected} select={select} />;
  return (
    <AssignmentNavigation.Provider value={{ open, selected: selected?.id, delivery }}>
      <div className="hyper-conversation-grid">
        {children}
        {compact === false && (
          <ResizableInspector
            storageKey="zeek-studio-hyper-activity-width"
            minContentWidth={460}
            label="Resize activity"
            panelClassName="hyper-desktop-status"
          >
            {activity}
          </ResizableInspector>
        )}
        {compact && drawer && (
          <ObjectiveStatusDrawer close={() => setDrawer(false)}>
            {activity}
          </ObjectiveStatusDrawer>
        )}
      </div>
    </AssignmentNavigation.Provider>
  );
}

function Coordination({
  scope,
  epoch,
  enabled,
  openUserSettings,
  dispatchEnabled,
  capacity,
  startup,
}: {
  scope: string;
  epoch: string;
  enabled: boolean;
  openUserSettings?: () => void;
  dispatchEnabled: boolean;
  capacity: unknown;
  startup: RecordValue;
}) {
  const t = useTranslation();
  const { api, objectiveSource } = useClient();
  const origin = objectiveSource?.databaseEpoch === epoch ? objectiveSource : undefined;
  const selectionKey = JSON.stringify(["zeek-hyper-selection", scope, epoch]);
  const selectedChatKey = chatKey(scope, epoch);
  const [rememberedChat, setRememberedChat] = useState(() => {
    try { return origin ? "" : localStorage.getItem(selectedChatKey) || ""; } catch { return ""; }
  });
  const [id, setId] = useState(() => {
    if (origin) return origin.objectiveId;
    try {
      return localStorage.getItem(selectionKey) || "";
    } catch {
      return "";
    }
  });
  const sessionKey = JSON.stringify(["zeek-hyper-new-session", scope, epoch]);
  const [draftSession, setDraftSession] = useState(() => {
    try { return id ? "" : localStorage.getItem(sessionKey) || ""; } catch { return ""; }
  });
  const [view, setView] = useState<"conversation" | "directory">("conversation");
  const [watchTurn, setWatchTurn] = useState("");
  const [unreadJump, setUnreadJump] = useState<{ message_id: string }>();
  const [history, setHistory] = useState(false);
  const [knownHeading, setKnownHeading] = useState({ id: "", title: "" });
  const historyId = useId();
  const historyTrigger = useRef<HTMLButtonElement>(null);
  const historyAnchor = useRef<HTMLDivElement>(null);
  function closeHistory() {
    setHistory(false);
    historyTrigger.current?.focus();
  }
  useEffect(() => {
    if (!history) return;
    const outside = (event: PointerEvent) => {
      if (!historyAnchor.current?.contains(event.target as Node)) setHistory(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeHistory();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [history]);
  const [focus, setFocus] = useState<NoticeFocus | undefined>(() => origin && ({
    kind: "input", id: origin.inputId, revision: origin.revision,
  }));
  useEffect(() => {
    if (origin) {
      try { localStorage.setItem(selectionKey, origin.objectiveId); } catch { /* Window-local selection still works. */ }
    }
  }, [selectionKey, origin]);
  const [dispatchSettings, setDispatchSettings] = useState(false);
  const { ref, compact } = useObjectiveLayout();
  const navigationLayout = useObjectiveLayout(1020);
  const [chatDrawer, setChatDrawer] = useState(false);
  const chatTrigger = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (!navigationLayout.compact) setChatDrawer(false); }, [navigationLayout.compact]);
  const [drawer, setDrawer] = useState(false);
  const [entry, setEntry] = useState<ActivityEntry>({ initial: null });
  const [resultContext, setResultContext] = useState<{ goal: string; source: RecordValue }>();
  useEffect(() => {
    if (!compact || view !== "conversation") setDrawer(false);
  }, [compact, view]);
  const options = { path: { objective_id: id }, query: { plan_view: "summary" } };
  const visible = !!id && view === "conversation";
  const detail = useQuery("getHyperObjective", options, visible);
  const confirmedChat = id && detail.row.id === id ? text(detail.row.conversation_id) : "";
  const activeChat = confirmedChat || rememberedChat;
  const chat = useQuery("getHyperConversation", {
    path: { conversation_id: activeChat }, query: { include_activity: true },
  }, !!activeChat);
  const currentChat = activeChat && chat.row.id === activeChat ? chat.row : undefined;
  const chatTitle = text(currentChat?.topic || currentChat?.title);
  const unread = records(currentChat?.unread);
  useEffect(() => {
    if (!confirmedChat) return;
    setRememberedChat(confirmedChat);
    try { localStorage.setItem(selectedChatKey, confirmedChat); } catch { /* Window-local selection still works. */ }
    rememberLocation(chatKey(scope, epoch, confirmedChat), id);
  }, [confirmedChat, selectedChatKey, scope, epoch, id]);
  const currentTitle = detail.row.id === id ? text(detail.row.title) : "";
  useEffect(() => {
    if (currentTitle) setKnownHeading({ id, title: currentTitle });
  }, [id, currentTitle]);
  const selectedTitle = currentTitle || (knownHeading.id === id ? knownHeading.title : "");
  const heading = id === currentChat?.latest_objective_id && currentChat.topic
    ? chatTitle : text(record(detail.row.planning).summary) || selectedTitle;
  const chatOnly = !!activeChat && !id && chat.row.id === activeChat && number(chat.row.objective_count) === 0;
  const emptyHeading = activeChat ? "Conversation" : "New conversation";
  useEffect(() => {
    if (visible)
      return () =>
        api.evict("getHyperObjective", options);
  }, [api, id, visible]);
  function select(value: string, destination?: NoticeFocus, session = "", conversation = value === id ? activeChat : "") {
    setWatchTurn("");
    setUnreadJump(undefined);
    setResultContext(undefined);
    setEntry({ initial: destination?.kind === "target"
      ? { kind: "target", id: destination.id, goal: value, title: "" } : null });
    setFocus(destination);
    setId(value);
    setDraftSession(session);
    setRememberedChat(conversation);
    if (conversation) rememberLocation(chatKey(scope, epoch, conversation), value, session);
    try {
      if (conversation) localStorage.setItem(selectedChatKey, conversation);
      else localStorage.removeItem(selectedChatKey);
      if (value) localStorage.setItem(selectionKey, value);
      else localStorage.removeItem(selectionKey);
      if (session) localStorage.setItem(sessionKey, session);
      else localStorage.removeItem(sessionKey);
    } catch {
      /* The current window can still navigate without persistent storage. */
    }
    setView("conversation");
    setHistory(false);
    setDrawer(Boolean(compact && destination?.kind === "target"));
    setChatDrawer(false);
  }
  const navigation = {
    conversation: activeChat,
    epoch,
    newChat: () => select("", undefined, "", ""),
    openChat: (row: RecordValue) => {
      const conversation = text(row.id);
      const [incoming] = records(row.unread);
      if (incoming) {
        select(text(incoming.objective_id), undefined, "", conversation);
        setUnreadJump({ message_id: text(incoming.message_id) });
        return;
      }
      const location = readLocation(chatKey(scope, epoch, conversation));
      select(location?.objective ?? text(row.latest_objective_id), undefined, location?.workspaceSession, conversation);
    },
    removed: (conversation: string) => {
      try { localStorage.removeItem(chatKey(scope, epoch, conversation)); } catch { /* Optional cache. */ }
      if (conversation === activeChat) select("", undefined, "", "");
    },
  };
  useEffect(() => {
    if (activeChat && resourceUnavailable(chat.error)) navigation.removed(activeChat);
  }, [activeChat, chat.error]);
  const controls = id && (detail.error ? (
      <QueryError message={detail.error.message} retry={detail.reload} />
    ) : (
      <ObjectiveStatus
        key={"status:" + id}
        epoch={epoch}
        detail={detail.row}
        loading={!!id && !detail.loaded}
        enabled={enabled}
        dispatchEnabled={dispatchEnabled}
        capacity={capacity}
        openObjective={select}
        continueFrom={source => setResultContext({ goal: id, source })}
      />
    ));
  return (
    <Localized>
      <div className="hyper-session-shell" ref={navigationLayout.ref} data-narrow={navigationLayout.compact !== false}>
      {navigationLayout.compact === false && <ConversationNavigation {...navigation} />}
      <div ref={ref} className="hyper-console">
        <CoordinatorHeading>
          {navigationLayout.compact && <button type="button" className="hyper-show-sessions"
            ref={chatTrigger} aria-label={t("Open conversations")} title={t("Open conversations")}
            aria-haspopup="dialog" aria-expanded={chatDrawer} onClick={() => setChatDrawer(true)}>
            <Glyph name="sidebar" size={17} />
          </button>}
          <span aria-hidden="true" className="hyper-heading-slash">/</span>
          <div ref={historyAnchor} className="hyper-objective-picker" onBlur={event => {
            if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget))
              setHistory(false);
          }}>
            {chatOnly ? <strong className="hyper-chat-heading" data-no-i18n>{chatTitle}</strong> :
            <button ref={historyTrigger} type="button" aria-label={t("Objective history")}
              aria-description={selectedTitle || undefined} aria-expanded={history} aria-controls={historyId}
              className="hyper-objective-title" onClick={() => setHistory(!history)}>
              <span data-no-i18n title={chatTitle || selectedTitle}>
                {compactRequirement(chatTitle || heading) || t(emptyHeading)}
              </span>
              <Glyph name="down" size={13} />
            </button>}
            {history && !chatOnly && <ObjectiveHistory key={activeChat} conversation={activeChat}
              panelId={historyId} selected={id} select={(value, title) => {
              setKnownHeading({ id: value, title });
              select(value, undefined, "", activeChat);
              historyTrigger.current?.focus();
            }} close={closeHistory} />}
          </div>
        </CoordinatorHeading>
        <div className="hyper-toolbar">
          <div
            className="hyper-views"
            ref={bindTabIndicator}
            role="group"
            aria-label={t("HyperAgent")}
          >
            <button
              aria-pressed={view === "conversation"}
              title={t("Conversation")}
              onClick={() => setView("conversation")}
            >
              <Glyph name="chat" />
              <span>{t("Conversation")}</span>
            </button>
            <button
              aria-pressed={view === "directory"}
              title="Workspace directory"
              onClick={() => {
                setView("directory");
                setHistory(false);
              }}
            >
              <Glyph name="folder" />
              <span>Workspace directory</span>
            </button>
          </div>
          <div className="hyper-toolbar-actions">
            {enabled && !dispatchEnabled ? (
              <button type="button" className="hyper-planning-mode" aria-label={t("Dispatch settings")}
                aria-haspopup="dialog" aria-description={t("Planning only") + ". " + t("Enable automatic dispatch before sending tasks you want a workspace to execute.")}
                data-tooltip={t("Enable automatic dispatch before sending tasks you want a workspace to execute.")}
                onClick={() => setDispatchSettings(true)}>
                <Glyph name="settings" size={15} /><span>{t("Planning only")}</span>
              </button>
            ) : (
              <IconButton icon="settings" label="Dispatch settings" aria-haspopup="dialog"
                onClick={() => setDispatchSettings(true)} />
            )}
            {dispatchSettings && (
              <DispatchSettings close={() => setDispatchSettings(false)} />
            )}
            {compact && view === "conversation" && (
              <IconButton
                icon="checklist"
                label="Open activity"
                aria-haspopup="dialog"
                aria-expanded={drawer}
                onClick={(event) => {
                  event.currentTarget.focus({ preventScroll: true });
                  setHistory(false);
                  setEntry({ initial: null });
                  setDrawer(true);
                }}
              />
            )}
          </div>
        </div>
        <div className="hyper-notices">
          <StartupRecoveryNotice progress={startup} />
          {!enabled && <div className="hyper-activation-notice" role="status">
            <Glyph name="pause" size={16} />
            <div>
              <strong>HyperAgent is turned off</strong>
              <span>You can edit a draft and follow existing work.</span>
            </div>
            {openUserSettings && <button type="button" className="text-button" onClick={openUserSettings}>
              Open user settings
            </button>}
          </div>}
        </div>
        {view === "directory" ? (
          <HyperAgentDirectory startTask={session => select("", undefined, session, activeChat)} />
        ) : (
          <ConversationLayout
            entry={entry}
            compact={compact}
            drawer={drawer}
            setDrawer={setDrawer}
            delivery={(receipt, revision) => select(id, { kind: "delivery", id: receipt, revision })}
            panel={{
              conversation: activeChat, objective: id, epoch, enabled, controls: controls || undefined,
              continueFrom: (goal, source) => {
                if (goal !== id) select(goal, undefined, "", activeChat);
                else setDrawer(false);
                setResultContext({ goal, source });
              },
            }}
          >
            <ObjectiveConversation
              key={objectiveDraftSlot(scope, epoch, id, activeChat, draftSession)}
              id={id}
              conversation={activeChat}
              unread={unread}
              unreadJump={unreadJump}
              draftSession={draftSession}
              scope={scope}
              epoch={epoch}
              detail={detail.row}
              coordinationEnabled={enabled}
              canSend={
                !id ||
                (detail.loaded &&
                  !detail.error &&
                  detail.row.intent !== "stopped")
              }
              select={(value, destination) => select(value, destination, "", activeChat)}
              resumeChat={draftSession || activeChat ? () => select("", undefined, "", activeChat) : undefined}
              watchTurn={watchTurn}
              acceptTurn={(chatId, turn) => {
                if (chatId !== activeChat) select(id, undefined, "", chatId);
                setWatchTurn(turn);
              }}
              focus={focus}
              clearFocus={() => setFocus(undefined)}
              continueSource={resultContext?.goal === id ? resultContext?.source : undefined}
              clearContinueSource={() => setResultContext(undefined)}
            />
          </ConversationLayout>
        )}
      </div>
      {navigationLayout.compact && chatDrawer && <ConversationDrawer {...navigation}
        close={() => { setChatDrawer(false); chatTrigger.current?.focus(); }} />}
      </div>
    </Localized>
  );
}

function ConnectedCoordinator({ scope, openUserSettings }: { scope: string; openUserSettings?: () => void }) {
  const { api, navigate, objectiveSource } = useClient();
  const t = useTranslation();
  const state = useQuery("getHyperAgent");
  const epoch = text(state.row.database_epoch);
  const stale = !!epoch && interruptedConnection(state.error);
  const capacity = record(state.row.capacity);
  const full = capacity.available === 0;
  const enabled = state.row.enabled !== false;
  const dispatch = enabled && state.row.dispatch_enabled === true;
  const previous = useRef<{ epoch: string; full: boolean; dispatch: boolean } | null>(null);
  useEffect(() => {
    if (!epoch || !capacity.service_limit) return;
    const last = previous.current;
    previous.current = { epoch, full, dispatch };
    if (last?.epoch === epoch && (last.full !== full || last.dispatch !== dispatch)) {
      api.refresh("listHyperTasks");
      api.refresh("getHyperTask");
    }
  }, [api, epoch, capacity.service_limit, full, dispatch]);
  if (state.error && !stale)
    return <><CoordinatorHeading />
      <QueryError message={state.error.message} retry={state.reload} busy={state.loading} /></>;
  if (!epoch)
    return (
      <Localized><CoordinatorHeading />
        <p role="status" className="hyper-empty">
          Loading…
        </p>
      </Localized>
    );
  if (objectiveSource && objectiveSource.databaseEpoch !== epoch)
    return <Localized><CoordinatorHeading /><p className="hyper-empty" role="status">
      This request belongs to a different database version.
    </p><Button onClick={() => navigate("hyperagent")}>Show full conversation</Button></Localized>;
  return (
    <div className="hyper-connection-view">
      {stale && state.error && <div className="hyper-activation-notice" role="alert">
        <Glyph name="pause" size={16} />
        <span>{t("Showing the last confirmed HyperAgent state.")} {t(state.error.message)}</span>
        <Button icon="refresh" disabled={state.loading} onClick={() => void state.reload().catch(() => {})}>
          {t("Retry")}
        </Button>
      </div>}
      <fieldset className="hyper-connection-content" disabled={stale}>
        <OverlaySuspended.Provider value={stale}>
          <Coordination
            key={epoch}
            scope={scope}
            epoch={epoch}
            enabled={enabled}
            openUserSettings={openUserSettings}
            dispatchEnabled={dispatch}
            capacity={capacity}
            startup={record(state.row.startup_recovery)}
          />
        </OverlaySuspended.Provider>
      </fieldset>
    </div>
  );
}

export function HyperAgentPage({ openUserSettings }: { openUserSettings?: () => void } = {}) {
  const client = useClient();
  const generation = useSyncExternalStore(
    client.api.subscribe,
    () => client.api.connectionGeneration,
  );
  if (!client.connected)
    return (
      <Localized><CoordinatorHeading />
        <p className="hyper-empty">Connect to open HyperAgent.</p>
      </Localized>
    );
  const scope = serviceScope(client);
  return (
    <ConnectedCoordinator
      key={JSON.stringify([scope, generation])}
      scope={scope}
      openUserSettings={openUserSettings}
    />
  );
}
