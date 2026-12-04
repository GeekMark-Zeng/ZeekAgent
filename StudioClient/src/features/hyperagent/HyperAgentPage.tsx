import { useEffect, useId, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { serviceScope } from "../../state/service-scope";
import { interruptedConnection, resourceUnavailable } from "../../state/resource-errors";
import { Button, Glyph, IconButton } from "../../ui";
import { ResizableInspector } from "../shared/ResizableInspector";
import { OverlaySuspended } from "../shared/overlay-suspension";
import { HyperAgentDirectory } from "./HyperAgentDirectory";
import { DispatchSettings } from "./DispatchSettings";
import { ExecutionCapacity } from "./ExecutionCapacity";
import { CoordinationBasis } from "./CoordinationContext";
import { RestoreReview } from "./RestoreReview";
import { StartupRecoveryNotice } from "./StartupRecoveryNotice";
import { DeliveryChecklist } from "./DeliveryChecklist";
import { ObjectiveConversation, QueryError } from "./ObjectiveConversation";
import {
  ObjectiveStatusDrawer,
  useObjectiveLayout,
} from "./ObjectiveStatusDrawer";
import { ObjectiveHistory } from "./ObjectiveHistory";
import { ConversationDrawer, ConversationNavigation } from "./ConversationNavigation";
import { chatKey, readLocation, rememberLocation } from "./conversation-location";
import { objectiveStatus } from "./objective-status";
import { assessmentDigest } from "./settled-workspace-report";
import { TaskDetail, WorkItemQueue } from "./WorkItemQueue";
import { AssignmentNavigation, type AssignmentSelection } from "./assignment-navigation";
import { CoordinationAttention } from "./CoordinationAttention";
import { AcceptanceReport } from "./AcceptanceReport";
import { SynthesisCard } from "./DeliveryCards";
import { compactRequirement, RequirementText } from "./RequirementText";
import { NotificationInbox, ObjectiveNoticeUpdates, useNoticeCounts, type NoticeFocus } from "./NotificationInbox";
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
      <Glyph name="tower" />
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
  selected,
  focusAttention,
  back,
  openObjective,
}: {
  detail: RecordValue;
  loading: boolean;
  epoch: string;
  dispatchEnabled: boolean;
  enabled: boolean;
  capacity: unknown;
  selected: AssignmentSelection | null;
  focusAttention: number;
  back: () => void;
  openObjective: (id: string, focus: NoticeFocus) => void;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const [pending, setPending] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);
  const [error, setError] = useState("");
  const intent = text(detail.intent);
  const status = objectiveStatus(detail, "detail");
  const canControl = !detail.review_required || detail.has_reviewed_tasks === true;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (selected) heading.current?.focus({ preventScroll: true }); }, [selected]);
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
        ) : selected ? (
          <section className="hyper-focused-assignment" aria-label={t("Work item details")}>
            <button type="button" className="text-button" onClick={back}>
              <Glyph name="back" size={13} />{t("Back to requirements")}
            </button>
            <small data-no-i18n>{selected.workspace}</small>
            <h3 ref={heading} tabIndex={-1} data-no-i18n>{selected.outcome}</h3>
            {selected.requirement && selected.requirement !== selected.outcome &&
              <RequirementText value={selected.requirement} />}
            <TaskDetail key={selected.id} row={{ id: selected.id }} goal={text(detail.id)} focused />
            {selected.rootPath && <details className="hyper-workspace-path">
              <summary>{t("Workspace details")}</summary>
              <code data-no-i18n>{selected.rootPath}</code></details>}
          </section>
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
            {record(detail.completion).id
              ? <AcceptanceReport source={{ kind: "delivery", goal: text(detail.id),
                receipt: record(detail.completion), current: true }} />
              : <AcceptanceReport source={{ kind: "progress", goal: text(detail.id), objective: detail }} />}
            <CoordinationAttention goal={text(detail.id)} openObjective={openObjective} focusRequest={focusAttention} />
            {!!detail.synthesis && <SynthesisCard decision={record(detail.synthesis)} />}
            {!!detail.restore_id && <RestoreReview key={text(detail.id) + text(detail.restore_id)}
              goal={detail} epoch={epoch} enabled={enabled} />}
            <DeliveryChecklist
              key={text(detail.id)}
              goal={text(detail.id)}
              initiallyOpen
              settled={!!assessmentDigest(detail)}
              revision={`${number(detail.input_revision)}:${number(detail.requirements_revision)}`}
            />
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
                <CoordinationBasis key={text(detail.id) + ":context"} goal={text(detail.id)}
                  epoch={number(detail.context_epoch)} />
              </div>
            </details>
            {number(detail.work_item_count) > 0 && (
              <WorkItemQueue
                goal={text(detail.id)}
                revision={number(detail.input_revision)}
                total={number(detail.work_item_count)}
              />
            )}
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
  const { unread, reminders } = useNoticeCounts();
  const [noticesOpen, setNoticesOpen] = useState(false);
  const [noticeStage, setNoticeStage] = useState<RecordValue | null>(null);
  const noticePanel = useRef<HTMLDivElement>(null);
  const noticeTrigger = useRef<HTMLDivElement>(null);
  const noticePanelId = useId();
  function showNotices(stage: RecordValue | null = null) {
    setNoticeStage(stage);
    setNoticesOpen(true);
    setHistory(false);
  }
  function closeNotices(restoreFocus = false) {
    setNoticesOpen(false);
    setNoticeStage(null);
    if (restoreFocus) noticeTrigger.current?.querySelector("button")?.focus();
  }
  useEffect(() => {
    if (!noticesOpen) return;
    noticePanel.current?.querySelector("section")?.focus({ preventScroll: true });
    const outside = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!noticePanel.current?.contains(target) && !noticeTrigger.current?.contains(target)) closeNotices();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      closeNotices(true);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [noticesOpen]);
  const [dispatchSettings, setDispatchSettings] = useState(false);
  const { ref, compact } = useObjectiveLayout();
  const navigationLayout = useObjectiveLayout(1020);
  const [chatDrawer, setChatDrawer] = useState(false);
  const chatTrigger = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (!navigationLayout.compact) setChatDrawer(false); }, [navigationLayout.compact]);
  const [drawer, setDrawer] = useState(false);
  const [selectedTask, setSelectedTask] = useState<AssignmentSelection | null>(null);
  const [focusAttention, setFocusAttention] = useState(0);
  const sourceButton = useRef<HTMLElement | null>(null);
  function inspectTask(item: AssignmentSelection) {
    setFocusAttention(0);
    sourceButton.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setSelectedTask(item);
    if (compact) setDrawer(true);
  }
  function overview() {
    setSelectedTask(null);
    if (compact) setDrawer(true);
    else if (sourceButton.current?.isConnected) sourceButton.current.focus({ preventScroll: true });
  }
  useEffect(() => {
    if (!compact || view !== "conversation") setDrawer(false);
  }, [compact, view]);
  const options = { path: { objective_id: id }, query: { plan_view: "summary" } };
  const visible = !!id && view === "conversation";
  const detail = useQuery("getHyperObjective", options, visible);
  const confirmedChat = id && detail.row.id === id ? text(detail.row.conversation_id) : "";
  const activeChat = confirmedChat || rememberedChat;
  const chat = useQuery("getHyperConversation", { path: { conversation_id: activeChat } }, !!activeChat);
  const chatTitle = chat.row.id === activeChat ? text(chat.row.title) : "";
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
  const chatOnly = !!activeChat && !id && chat.row.id === activeChat && number(chat.row.objective_count) === 0;
  const emptyHeading = chatOnly ? "Conversation" : activeChat ? "New objective" : "New conversation";
  useEffect(() => {
    if (visible)
      return () =>
        api.evict("getHyperObjective", options);
  }, [api, id, visible]);
  function select(value: string, destination?: NoticeFocus, session = "", conversation = value === id ? activeChat : "") {
    setWatchTurn("");
    setSelectedTask(null);
    setFocusAttention(0);
    sourceButton.current = null;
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
    closeNotices();
    setHistory(false);
    setDrawer(false);
    setChatDrawer(false);
  }
  const navigation = {
    conversation: activeChat, objective: id,
    epoch,
    newChat: () => select("", undefined, "", ""),
    openChat: (row: RecordValue) => {
      const conversation = text(row.id);
      const location = readLocation(chatKey(scope, epoch, conversation));
      select(location?.objective ?? text(row.latest_objective_id), undefined, location?.workspaceSession, conversation);
    },
    openGoal: (goal: string) => select(goal, undefined, "", activeChat),
    removed: (conversation: string) => {
      try { localStorage.removeItem(chatKey(scope, epoch, conversation)); } catch { /* Optional cache. */ }
      if (conversation === activeChat) select("", undefined, "", "");
    },
  };
  useEffect(() => {
    if (activeChat && resourceUnavailable(chat.error)) navigation.removed(activeChat);
  }, [activeChat, chat.error]);
  const status =
    detail.error && id ? (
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
        selected={selectedTask}
        focusAttention={focusAttention}
        back={overview}
        openObjective={select}
      />
    );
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
          {chatTitle && !chatOnly && chatTitle !== selectedTitle && <>
            <span aria-hidden="true" className="hyper-heading-slash">/</span>
            <span className="hyper-chat-heading" title={chatTitle} data-no-i18n>{compactRequirement(chatTitle)}</span>
          </>}
          <span aria-hidden="true" className="hyper-heading-slash">/</span>
          <div ref={historyAnchor} className="hyper-objective-picker" onBlur={event => {
            if (event.relatedTarget instanceof Node && !event.currentTarget.contains(event.relatedTarget))
              setHistory(false);
          }}>
            {chatOnly ? <strong className="hyper-chat-heading" data-no-i18n>{chatTitle}</strong> :
            <button ref={historyTrigger} type="button" aria-label={t("Objective history")}
              aria-description={selectedTitle || undefined} aria-expanded={history} aria-controls={historyId}
              className="hyper-objective-title" onClick={() => setHistory(!history)}>
              <span data-no-i18n title={selectedTitle}>
                {compactRequirement(selectedTitle) || t(id ? "Objective history" : emptyHeading)}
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
            role="group"
            aria-label={t("HyperAgent")}
          >
            <button
              aria-pressed={view === "conversation"}
              title={t(chatOnly ? "Conversation" : "Objective conversation")}
              onClick={() => setView("conversation")}
            >
              <Glyph name="chat" />
              <span>{t(chatOnly ? "Conversation" : "Objective conversation")}</span>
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
            <div ref={noticeTrigger} className="hyper-notice-trigger" data-unread={reminders > 0}>
              <IconButton icon="bell" label="Coordination notifications"
                aria-expanded={noticesOpen} aria-controls={noticesOpen ? noticePanelId : undefined}
                aria-description={t("{count} unread").replace("{count}", String(unread))}
                onClick={() => noticesOpen ? closeNotices() : showNotices()} />
            </div>
            {noticesOpen && <div id={noticePanelId} ref={noticePanel} className="hyper-notice-popover">
              <NotificationInbox goal={id} epoch={epoch} openObjective={select}
                stage={noticeStage} setStage={setNoticeStage} close={() => closeNotices(true)} />
            </div>}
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
            {compact && view === "conversation" && !chatOnly && (
              <IconButton
                icon="checklist"
                label="Open objective status"
                aria-haspopup="dialog"
                aria-expanded={drawer}
                onClick={(event) => {
                  event.currentTarget.focus({ preventScroll: true });
                  setHistory(false);
                  setSelectedTask(null);
                  setDrawer(true);
                }}
              />
            )}
            <button type="button" className="hyper-new-goal" aria-label={t("New objective")}
              data-tooltip={compact ? t("New objective") : undefined}
              disabled={!!id && !activeChat && !detail.loaded}
              onClick={() => select("", undefined, "", activeChat)}
            ><Glyph name="plus" size={15} /><span>{t("New objective")}</span></button>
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
          <AssignmentNavigation.Provider value={{ open: inspectTask, selected: selectedTask?.id,
            attention: () => {
              setSelectedTask(null);
              setFocusAttention(value => value + 1);
              if (compact) setDrawer(true);
            },
            delivery: (receipt, revision) => select(id, { kind: "delivery", id: receipt, revision }) }}>
          <div className="hyper-conversation-grid">
            <ObjectiveConversation
              key={JSON.stringify([id, focus?.kind === "input" ? undefined : focus, draftSession, !id && activeChat])}
              id={id}
              conversation={activeChat}
              draftSession={draftSession}
              scope={scope}
              epoch={epoch}
              detail={detail.row}
              coordinationEnabled={enabled}
              notices={visible && detail.row.id === id && !detail.error && !focus &&
                <ObjectiveNoticeUpdates key={id} goal={id} epoch={epoch}
                  openStage={showNotices} openObjective={select} showHistory={() => showNotices()} />}
              canSend={
                !id ||
                (detail.loaded &&
                  !detail.error &&
                  detail.row.intent !== "stopped")
              }
              select={value => select(value, undefined, "", activeChat)}
              watchTurn={watchTurn}
              acceptTurn={(chatId, turn) => {
                if (chatId !== activeChat) select(id, undefined, "", chatId);
                setWatchTurn(turn);
              }}
              focus={focus}
              clearFocus={() => setFocus(undefined)}
            />
            {compact === false && (!!id || !activeChat) && (
              <ResizableInspector
                storageKey="zeek-studio-hyper-inspector-width"
                minContentWidth={460}
                label="Resize objective status"
                panelClassName="hyper-desktop-status"
              >
                {status}
              </ResizableInspector>
            )}
            {compact && drawer && (
              <ObjectiveStatusDrawer close={() => setDrawer(false)}>
                {status}
              </ObjectiveStatusDrawer>
            )}
          </div>
          </AssignmentNavigation.Provider>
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
