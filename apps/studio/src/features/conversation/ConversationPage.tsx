import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useQuery, useCurrentSession } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { serviceScope } from "../../../../../packages/client-core/service-scope";
import { useRunStream } from "../../state/use-run-stream";
import { useSessionTitleJob } from "../../state/use-session-title-job";
import { record, text, number, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { OperationMenu } from "../shared/OperationMenu";
import { WorkspaceCoordination } from "../hyperagent/TaskControls";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Composer } from "./Composer";
import { ConversationTranscript } from "./ConversationTranscript";
import { ConversationViewport } from "./ConversationViewport";
import { PendingConversation } from "./PendingConversation";
import { usePendingMessages } from "./use-pending-messages";
import { ApprovalCard, QuestionCard } from "./PendingDecisions";
import { ApprovalContinuation } from "./ApprovalContinuation";
import { ContextPanel } from "./ContextPanel";
import { ChangesPanel } from "../changes/ChangesPanel";
import type { DeliveryChange } from "../changes/use-change-overview";
import type { CheckpointTarget } from "../shared/use-checkpoint-details";
import { useWorkingCopy } from "../changes/use-working-copy";
import { WorkingCopyNotice } from "../changes/WorkingCopyNotice";
import { RunRecoveryNotice } from "./RunRecoveryNotice";
import { CheckpointsPanel } from "./CheckpointsPanel";
import { SessionTracePanel } from "./SessionTracePanel";
import { BrowserPanel } from "../browser/BrowserPanel";
import { VerificationPreview } from "../browser/VerificationPreview";
import { WorkspaceFilePreview } from "../workspaces/WorkspaceFilePreview";
import { AgentBrowserPanel } from "../browser/AgentBrowserPanel";
import { isAgentBrowserTabId } from "../../../../../packages/client-core/browser/agent-browser-id";
import { DockLayout } from "../docking/DockLayout";
import { showPanel, addBrowserTab } from "../docking/layout";
import { isBrowserTabId } from "../../../../../contracts/ipc/tab-contract";
import type { DockviewApi } from "dockview-react";
import { resourceUnavailable } from "../../../../../packages/client-core/resource-errors";
import { RunFailureNotice } from "./RunFailureNotice";
import { currentTools } from "./tool-presentation";
import { ConversationLoading } from "./ConversationLoading";
import { withQuestionAnswers } from "../../../../../packages/client-core/conversation/question-answers";
import { withSteeringInputs } from "../../../../../packages/client-core/conversation/steering-messages";
import { mergeRunInputs } from "../../../../../packages/client-core/runs/run-inputs";
import { ContextOwnerListError, useContextOwner } from "./ContextOwner";
import { contextAgentName } from "../../../../../packages/client-core/conversation/context-owners";
import type { ContextStatusView } from "./ContextStatus";
import { ConversationMetrics } from "./ConversationMetrics";
import { SessionAgentHeader } from "./SessionAgentHeader";

export function ConversationPage({
  heading,
  draftKey = "initial",
}: {
  heading?: ReactNode;
  draftKey?: string;
}) {
  const session = useCurrentSession();
  const client = useClient();
  const scope = serviceScope(client);
  const { selectedSessionId, selectSession, workspaceId, selectWorkspace } =
    client;
  const [promotion, setPromoted] = useState<{
    scope: string;
    id: string;
    key: string;
  }>();
  const promoted = promotion?.scope === scope ? promotion : undefined;
  const [workspaceDraft, setWorkspaceDraft] = useState<{
    workspaceId: string;
    key: string;
    scope: string;
    revision: number;
  }>();
  useSessionTitleJob(selectedSessionId, true);
  // Preserve the composer while a draft becomes a session, but never reuse
  // that session's component state when returning to an empty conversation.
  const draftScope = `${scope}:${draftKey}:${promoted?.id || ""}`;
  // Leaving an explicitly bound draft must not recreate its original key.
  const workspaceRevision =
    workspaceDraft?.scope === draftScope ? workspaceDraft.revision : 0;
  const blankKey =
    workspaceDraft?.scope === draftScope &&
    workspaceDraft.workspaceId === workspaceId
      ? workspaceDraft.key
      : `draft:${scope}:${workspaceId}:${draftKey}:${promoted?.id || ""}:${workspaceRevision}`;
  const viewKey = selectedSessionId
    ? promoted?.id === selectedSessionId
      ? promoted.key
      : `session:${scope}:${selectedSessionId}`
    : blankKey;
  if (selectedSessionId && resourceUnavailable(session.error))
    return (
      <Localized>
        <div className="empty">
          <Glyph name="archive" size={28} />
          <h3>Session unavailable</h3>
          <p>The session was deleted or is no longer accessible.</p>
          <Button primary icon="plus" onClick={() => selectSession("")}>
            New session
          </Button>
        </div>
      </Localized>
    );
  return (
    <SessionConversation
      heading={heading}
      key={viewKey}
      draftKey={viewKey}
      session={session.row}
      onWorkspaceSelected={(id) => {
        if (!selectedSessionId)
          setWorkspaceDraft((previous) => ({
            workspaceId: id,
            key: viewKey,
            scope: draftScope,
            revision:
              previous?.scope === draftScope ? previous.revision + 1 : 1,
          }));
        selectWorkspace(id);
      }}
      onSessionCreated={(created) => {
        setPromoted({ scope, id: text(created.id), key: viewKey });
        selectSession(text(created.id));
      }}
    />
  );
}
function SessionConversation({
  heading,
  session,
  draftKey,
  onSessionCreated,
  onWorkspaceSelected,
}: {
  heading?: ReactNode;
  session: RecordValue;
  draftKey: string;
  onSessionCreated: (session: RecordValue) => void;
  onWorkspaceSelected: (id: string) => void;
}) {
  const {
    api,
    selectedSessionId,
    openAction,
    conversationSource,
    connected,
    connecting,
    setShowConnection,
    notice,
    workspaceId,
    endpoint,
  } = useClient();
  const [draftSettings, setDraftSettings] = useState<RecordValue>(() => ({
    workspace_id: workspaceId || null,
    execution_mode: "trusted_local",
  }));
  const [acceptedSteering, setAcceptedSteering] = useState<RecordValue[]>([]);
  const [viewingAgent, setViewingAgent] = useState("");
  const selectView = useRef<((id: string) => void) | null>(null);
  const registerViewSelect = useCallback(
    (select: ((id: string) => void) | null) => {
      selectView.current = select;
    },
    [],
  );
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
    null,
  );
  // A creation receipt still identifies the first run after a follow-up
  // or replay. Reopened idle sessions must resolve their latest turn.
  const [runId, setRunId] = useState(text(session.active_run_id));
  const [runResolved, setRunResolved] = useState(false);
  const [runLookupError, setRunLookupError] = useState("");
  const [runLookupRetry, setRunLookupRetry] = useState(0);
  const dock = useRef<DockviewApi | null>(null);
  const [deliveryChange, setDeliveryChange] = useState<DeliveryChange>();
  const [checkpointReveal, setCheckpointReveal] = useState<CheckpointTarget>();
  const source =
    conversationSource?.sessionId === selectedSessionId
      ? conversationSource
      : undefined;
  const panelRequest = useMemo(() => {
    if (!source) return;
    switch (source.kind) {
      case "checkpoint": return { id: "checkpoints" as const };
      case "delivery_file": return { id: "changes" as const };
      case "browser_execution": return { id: `agent-browser:${source.id}` as const };
      case "browser_report": return { id: "verification" as const };
      default: return { id: "conversation" as const };
    }
  }, [source]);
  useEffect(() => {
    if (source?.kind === "checkpoint") {
      setCheckpointReveal({
        sessionId: selectedSessionId,
        runId: source.runId,
        checkpointId: source.id,
      });
    } else if (source?.kind === "delivery_file") {
      const { path, digest, revalidated } = source;
      setDeliveryChange({
        runId: source.runId, messageId: source.id, path,
        files: [{ path, after_hash: digest, revalidated }],
      });
    }
  }, [source, selectedSessionId]);
  const openChange = (change: DeliveryChange) => {
    setDeliveryChange(change);
    if (dock.current) showPanel(dock.current, "changes", t);
  };
  const copyId = text(session.working_copy_id);
  const copy = useWorkingCopy(copyId);
  const t = useTranslation();
  const view = useRunStream(runId);
  const messages = useQuery(
    "listMessages",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId && runResolved && !runId,
  );
  const runQuery = useQuery("getRun", { path: { run_id: runId } }, !!runId);
  const run =
    !view.loaded || number(runQuery.row.version) > number(view.run.version)
      ? runQuery.row
      : view.run;
  const inputs = useMemo(
    () =>
      mergeRunInputs(
        acceptedSteering.filter((input) => input.run_id === run.id),
        view.inputs,
      ),
    [acceptedSteering, view.inputs, run.id],
  );
  const history = useMemo(
    () =>
      withSteeringInputs(
        withQuestionAnswers(
          view.loaded ? view.messages : messages.rows,
          view.questions,
          inputs,
        ),
        inputs,
        run,
      ),
    [view.loaded, view.messages, messages.rows, view.questions, inputs, run],
  );
  const developmentId = text(run.development_id);
  const pendingMessages = usePendingMessages(history);
  const tasks = useQuery(
    "listAgentTasks",
    {
      path: { development_id: developmentId },
    },
    !!developmentId,
  );
  const contextOwner = useContextOwner(view.invocations, history, viewingAgent);
  const currentAgent = contextOwner.known.find(
    (item) => item.id === contextOwner.displayId,
  );
  const agentName = currentAgent ? contextAgentName(currentAgent) : "";
  const contextView: ContextStatusView = {
    endpoint,
    sessionId: selectedSessionId,
    invocationId: contextOwner.displayId,
    runId: text(currentAgent?.run_id) || runId,
    runStatus: run.status === undefined ? "" : text(run.status),
    invocationStatus: text(currentAgent?.status),
    agentName,
    isMain: !contextOwner.selected,
  };
  const activeTools = useMemo(
    () => currentTools(run, view.activeTools || [], view.streamState),
    [run.id, run.generation, run.status, view.activeTools, view.streamState],
  );
  useEffect(() => {
    if (session.active_run_id) setRunId(text(session.active_run_id));
  }, [session.active_run_id]);
  useEffect(() => {
    if (
      !connected ||
      !selectedSessionId ||
      runId ||
      session.active_run_id ||
      session.id !== selectedSessionId
    )
      return;
    let disposed = false;
    setRunLookupError("");
    void api
      .list("listTurns", { path: { session_id: selectedSessionId }, query: { latest_only: true } })
      .then(async (turns) => {
        if (disposed) return;
        const last = turns.at(-1);
        const effectiveRun = text(last?.effective_run_id);
        if (!last || effectiveRun) {
          setRunId(effectiveRun);
          setRunResolved(true);
          return;
        }
        // Older imported turns can lack an effective execution reference.
        const runs = await api.list("listTurnRuns", {
          path: { turn_id: text(last.id) },
        });
        if (!disposed) {
          setRunId(text(runs.at(-1)?.id));
          setRunResolved(true);
        }
      })
      .catch((error) => {
        if (!disposed) setRunLookupError(error.message);
      });
    return () => {
      disposed = true;
    };
  }, [
    api,
    selectedSessionId,
    connected,
    runId,
    session.id,
    session.active_run_id,
    runLookupRetry,
  ]);
  useEffect(() => {
    if (!runResolved || runId || !messages.loaded || !messages.row.next_cursor)
      return;
    let disposed = false;
    void api
      .list("listMessages", { path: { session_id: selectedSessionId } })
      .then((rows) => {
        if (!disposed)
          api.set(
            "listMessages",
            { path: { session_id: selectedSessionId } },
            { ...messages.row, items: rows, next_cursor: null },
          );
      })
      .catch((error) => {
        if (!disposed) setRunLookupError(error.message);
      });
    return () => {
      disposed = true;
    };
  }, [
    api,
    selectedSessionId,
    runResolved,
    runId,
    messages.loaded,
    messages.row.next_cursor,
    runLookupRetry,
  ]);
  const historyLoading =
    !!selectedSessionId &&
    !view.loaded &&
    (!!runId || !runResolved || !messages.loaded || !!messages.row.next_cursor);
  const recoveryRun = !viewingAgent && run.status === "recovery_required" ? run : undefined;
  const operationSource = source?.kind === "operation" ? source : undefined;
  const separateRecovery = recoveryRun && operationSource && recoveryRun.id !== operationSource.runId;
  const scope = {
    session_id: selectedSessionId,
    run_id: runId,
    turn_id: text(run.turn_id),
  };
  return (
    <Localized>
      <div className="conversation-layout">
        <DockLayout
          sessionId={selectedSessionId}
          panelRequest={panelRequest}
          sessionHeader={
            <SessionAgentHeader
              invocations={contextOwner.known}
              selected={viewingAgent}
              tasks={tasks.rows}
              run={run}
              connected={connected}
              streamState={view.streamState}
              onSelect={(id) => selectView.current?.(id)}
            />
          }
          controller={dock}
          toolbar={
            <Localized>
              <>
                {heading}
                <div className="actions">
                  <div
                    className="session-runtime-controls"
                    ref={setToolbarTarget}
                  />
                  <IconButton
                    icon="fork"
                    label="Fork this session"
                    disabled={!history.length}
                    onClick={() => {
                      const last = history.at(-1)!;
                      openAction({
                        operation: "previewFork",
                        options: { path: { session_id: selectedSessionId } },
                        initial: {
                          message_id: last.id,
                          expected_message_version: number(last.version, 1),
                        },
                      });
                    }}
                  />
                  <IconButton
                    icon="download"
                    label="Export or share session"
                    disabled={!selectedSessionId}
                    onClick={() =>
                      openAction({
                        operation: "exportSession",
                        options: { path: { session_id: selectedSessionId } },
                        initial: {
                          format: "markdown",
                          include_subagent_details: false,
                          include_artifacts: false,
                        },
                      })
                    }
                  />
                  <OperationMenu
                    groups={["Sessions", "Runs", "Context", "Exports"]}
                    scope={scope}
                  />
                </div>
              </>
            </Localized>
          }
          panels={{
            conversation: (
              <Localized>
                {" "}
                <section className="chat-pane" aria-label="Session">
                  {(!!record(run.execution_limit).work_item_id || !!run.execution_limit_ref) && (
                    <WorkspaceCoordination key={text(run.id)} run={run} />
                  )}
                  <ConversationViewport
                    messages={history}
                    source={source?.kind === "message" || source?.kind === "question" ||
                      source?.kind === "approval" ? source : undefined}
                    sourceReady={
                      !!session.id && !historyLoading && !viewingAgent &&
                      (source?.kind !== "message" || !contextOwner.resolving)
                    }
                    revision={view.revision}
                    data={messages.data}
                    onViewChange={setViewingAgent}
                    registerViewSelect={registerViewSelect}
                  >
                    {() => (
                      <>
                        {historyLoading && !pendingMessages.messages.length ? (
                          <ConversationLoading
                            error={
                              runLookupError ||
                              (view.streamState === "failed"
                                ? t("Unable to load the session.")
                                : messages.error?.message)
                            }
                            onRetry={() => {
                              if (runId) view.retry?.();
                              else {
                                setRunLookupRetry((value) => value + 1);
                                if (runResolved)
                                  void messages.reload().catch(() => {});
                              }
                            }}
                          />
                        ) : !history.length &&
                          !pendingMessages.messages.length ? (
                          <div className="welcome">
                            <Glyph name="logo" size={42} />
                            <h1>What are we building?</h1>
                            <p>
                              Give your agent a task. Follow the work and review
                              every change.
                            </p>
                            {(connecting || !connected) && (
                              <div className="welcome-actions">
                                {connecting ? (
                                  <div
                                    className="welcome-connection-status"
                                    role="status"
                                    aria-atomic="true"
                                  >
                                    <Glyph name="plug" size={16} />
                                    <span className="activity-loading">
                                      Connecting…
                                    </span>
                                  </div>
                                ) : (
                                  <Button
                                    primary
                                    onClick={() => setShowConnection(true)}
                                  >
                                    Connect
                                  </Button>
                                )}
                              </div>
                            )}
                          </div>
                        ) : (
                          <ConversationTranscript
                            streamState={view.streamState}
                            key={selectedSessionId}
                            messages={history}
                            invocations={contextOwner.known}
                            activeTools={activeTools}
                            run={run}
                            selectedInvocationId={viewingAgent}
                            tasks={tasks.rows}
                            session={session}
                            onRun={setRunId}
                            onOpenChange={openChange}
                          />
                        )}
                        {!viewingAgent &&
                          pendingMessages.messages.map((message) => (
                            <PendingConversation
                              key={message.id}
                              input={message.input}
                              first={!selectedSessionId}
                              accepted={!!message.receipt}
                              createdAt={message.createdAt}
                            />
                          ))}
                        <div hidden={!!viewingAgent}>
                          <WorkingCopyNotice
                            copyId={copyId}
                            copy={copy.row}
                            error={copy.error}
                          />
                          {view.approvals
                            .filter((approval) => approval.status === "pending")
                            .map((approval) => (
                              <ApprovalCard
                                key={text(approval.id)}
                                approval={approval}
                              />
                            ))}
                          {view.questions
                            .filter((question) => question.status === "pending")
                            .map((question) => (
                              <QuestionCard
                                key={text(question.id)}
                                question={question}
                                run={run}
                              />
                            ))}
                          <ApprovalContinuation
                            approvals={view.approvals}
                            generation={number(run.generation)}
                          />
                          {messages.error && (
                            <p className="error-panel">
                              {messages.error.message}
                            </p>
                          )}
                          <RunFailureNotice run={run} />
                        </div>
                        {separateRecovery && (
                          <RunRecoveryNotice key={text(recoveryRun.id)} sessionId={selectedSessionId} run={recoveryRun} />
                        )}
                        {(operationSource || recoveryRun) && (
                          <RunRecoveryNotice
                            key={operationSource?.runId || text(recoveryRun?.id)}
                            sessionId={selectedSessionId}
                            run={separateRecovery ? undefined : recoveryRun}
                            source={operationSource}
                          />
                        )}
                      </>
                    )}
                  </ConversationViewport>
                  <div hidden={!!viewingAgent}>
                    {(!selectedSessionId || !!session.id) && (
                      <Composer
                        session={selectedSessionId ? session : draftSettings}
                        run={run}
                        onRun={setRunId}
                        draftKey={draftKey}
                        onSessionCreated={onSessionCreated}
                        onPendingInput={pendingMessages.start}
                        onInputAccepted={pendingMessages.accept}
                        onSteeringAccepted={(input) =>
                          setAcceptedSteering((previous) =>
                            mergeRunInputs(
                              previous.filter(
                                (item) => item.run_id === input.run_id,
                              ),
                              [input],
                            ),
                          )
                        }
                        toolbarTarget={toolbarTarget}
                        status={
                          !viewingAgent ? (
                            <ConversationMetrics view={contextView} />
                          ) : undefined
                        }
                        onDraftChange={
                          !selectedSessionId ? setDraftSettings : undefined
                        }
                        onWorkspaceSelected={onWorkspaceSelected}
                      />
                    )}
                  </div>
                  {!!viewingAgent && (
                    <div className="agent-output-status">
                      <ConversationMetrics view={contextView} />
                    </div>
                  )}
                </section>
              </Localized>
            ),
            browser: (api) =>
              isAgentBrowserTabId(api.id) ? (
                <AgentBrowserPanel
                  sessionId={selectedSessionId}
                  executionId={api.id.slice("agent-browser:".length)}
                  expectedOwner={source?.kind === "browser_execution" && api.id === panelRequest?.id
                    ? source : undefined}
                  onTitle={(title, url) => {
                    if (api.title !== title) api.setTitle(title);
                    if (api.getParameters().browserUrl !== url)
                      api.updateParameters({ browserUrl: url });
                  }}
                  onNewTab={() => {
                    if (dock.current) addBrowserTab(dock.current, t);
                  }}
                />
              ) : (
                isBrowserTabId(api.id) && (
                  <BrowserPanel
                    tabId={api.id}
                    onTitle={(title, url) => {
                      if (api.title !== title) api.setTitle(title);
                      if (api.getParameters().browserUrl !== url)
                        api.updateParameters({ browserUrl: url });
                    }}
                    onNewTab={() => {
                      if (dock.current) addBrowserTab(dock.current, t);
                    }}
                  />
                )
              ),
            verification: <VerificationPreview sessionId={selectedSessionId}
              report={source?.kind === "browser_report" ? source : undefined} />,
            files: (
              <WorkspaceFilePreview
                workspaceId={
                  selectedSessionId ? text(session.workspace_id) : workspaceId
                }
              />
            ),
            changes: (
              <div className="dock-changes-panel">
                <ChangesPanel
                  session={session}
                  delivery={deliveryChange}
                  onDeliveryChange={setDeliveryChange}
                  onOpenCheckpoint={(target) => {
                    setCheckpointReveal(target);
                    if (dock.current) showPanel(dock.current, "checkpoints", t);
                  }}
                />
              </div>
            ),
            context: (
              <div className="inspector-scroll">
                <ContextPanel
                  sessionId={selectedSessionId}
                  owner={contextOwner}
                />
              </div>
            ),
            trace: (
              <div className="trace-dock-panel">
                {contextOwner.failed && (
                  <ContextOwnerListError retry={contextOwner.retry} />
                )}
                <SessionTracePanel
                  sessionId={selectedSessionId}
                  messages={history}
                  invocations={contextOwner.known}
                  selectedInvocationId={contextOwner.selected}
                  run={run}
                  events={view.events}
                  streamState={view.streamState}
                  loading={!view.loaded && messages.loading}
                />
              </div>
            ),
            checkpoints: (
              <CheckpointsPanel
                key={selectedSessionId}
                sessionId={selectedSessionId}
                onReplay={setRunId}
                onOpenChange={openChange}
                reveal={checkpointReveal}
              />
            ),
          }}
        />
      </div>
    </Localized>
  );
}
