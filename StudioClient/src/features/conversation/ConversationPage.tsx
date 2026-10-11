import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useQuery, useCurrentSession } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { useRunStream } from "../../state/use-run-stream";
import { useSessionTitleJob } from "../../state/use-session-title-job";
import {
  record,
  records,
  text,
  number,
  type RecordValue,
} from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized, useTranslation } from "../../i18n";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { Composer } from "./Composer";
import { ConversationTranscript } from "./ConversationTranscript";
import { ConversationViewport } from "./ConversationViewport";
import { PendingConversation } from "./PendingConversation";
import { ApprovalCard, QuestionCard } from "./PendingDecisions";
import { ContextPanel } from "./ContextPanel";
import { ChangesPanel } from "../changes/ChangesPanel";
import { useWorkingCopy } from "../changes/use-working-copy";
import { WorkingCopyNotice } from "../changes/WorkingCopyNotice";
import { RunDetails } from "./RunDetails";
import { RunOutputPanel } from "./RunOutputPanel";
import { DockLayout } from "../docking/DockLayout";
import { showPanel } from "../docking/layout";
import type { DockviewApi } from "dockview-react";
import { resourceUnavailable } from "../../state/resource-errors";
import { RunFailureNotice } from "./RunFailureNotice";
import { RunActivity } from "./RunActivity";
import { currentTools } from "./tool-presentation";
import { ActivityIndicator } from "./ActivityIndicator";
import { useContextOwner } from "./ContextOwner";
import { contextAgentName } from "./context-owners";
import type { ContextStatusView } from "./ContextStatus";

export function ConversationPage({
  draftKey = "initial",
  onContextViewChange,
}: {
  draftKey?: string;
  onContextViewChange?: (view: ContextStatusView) => void;
}) {
  const session = useCurrentSession();
  const { selectedSessionId, selectSession, workspaceId, endpoint } =
    useClient();
  const [promoted, setPromoted] = useState<{ id: string; key: string }>();
  useSessionTitleJob(selectedSessionId, true);
  // Preserve the composer while a draft becomes a session, but never reuse
  // that session's component state when returning to an empty conversation.
  const blankKey = `draft:${endpoint}:${workspaceId}:${draftKey}:${promoted?.id || ""}`;
  const viewKey = selectedSessionId
    ? promoted?.id === selectedSessionId
      ? promoted.key
      : `session:${endpoint}:${selectedSessionId}`
    : blankKey;
  if (selectedSessionId && resourceUnavailable(session.error))
    return (
      <Localized>
        <div className="empty">
          <Glyph name="archive" size={28} />
          <h3>Conversation unavailable</h3>
          <p>The session was deleted or is no longer accessible.</p>
          <Button primary icon="plus" onClick={() => selectSession("")}>
            New session
          </Button>
        </div>
      </Localized>
    );
  return (
    <SessionConversation
      key={viewKey}
      draftKey={viewKey}
      session={session.row}
      onContextViewChange={onContextViewChange}
      onSessionCreated={(created) => {
        setPromoted({ id: text(created.id), key: viewKey });
        selectSession(text(created.id));
      }}
    />
  );
}
function SessionConversation({
  session,
  draftKey,
  onSessionCreated,
  onContextViewChange,
}: {
  session: RecordValue;
  draftKey: string;
  onSessionCreated: (session: RecordValue) => void;
  onContextViewChange?: (view: ContextStatusView) => void;
}) {
  const {
    api,
    selectedSessionId,
    openAction,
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
  const [pendingInput, setPendingInput] = useState<RecordValue | null>(null);
  const [viewingAgent, setViewingAgent] = useState("");
  const [conversationHeader, setConversationHeader] =
    useState<HTMLDivElement | null>(null);
  const selectMain = useRef<(() => void) | null>(null);
  const selectAgent = useRef<((id: string) => void) | null>(null);
  const registerAgentSelect = useCallback(
    (select: ((id: string) => void) | null) => {
      selectAgent.current = select;
    },
    [],
  );
  const registerMainSelect = useCallback((select: (() => void) | null) => {
    selectMain.current = select;
  }, []);
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
    null,
  );
  const [runId, setRunId] = useState(
    text(session.active_run_id) ||
      text(record(api.sessionStart(selectedSessionId)?.run).run_id),
  );
  const dock = useRef<DockviewApi | null>(null);
  const copyId = text(session.working_copy_id);
  const copy = useWorkingCopy(copyId);
  const t = useTranslation();
  const view = useRunStream(runId);
  const messages = useQuery(
    "listMessages",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId && !view.loaded,
  );
  const runQuery = useQuery("getRun", { path: { run_id: runId } }, !!runId);
  const run =
    !view.loaded || number(runQuery.row.version) > number(view.run.version)
      ? runQuery.row
      : view.run;
  const history = view.loaded ? view.messages : messages.rows;
  const developmentId = text(run.development_id);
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
  useLayoutEffect(() => {
    onContextViewChange?.({
      endpoint,
      sessionId: selectedSessionId,
      invocationId: contextOwner.displayId,
      agentName,
      isMain: !contextOwner.selected,
    });
  }, [
    onContextViewChange,
    endpoint,
    selectedSessionId,
    contextOwner.displayId,
    contextOwner.selected,
    agentName,
  ]);
  const activeTools = useMemo(
    () => currentTools(run, view.activeTools || [], view.streamState),
    [run.id, run.generation, run.status, view.activeTools, view.streamState],
  );
  useEffect(() => {
    if (session.active_run_id) setRunId(text(session.active_run_id));
  }, [session.active_run_id]);
  useEffect(() => {
    if (!connected || !selectedSessionId || runId || session.active_run_id)
      return;
    let disposed = false;
    void api
      .list("listTurns", { path: { session_id: selectedSessionId } })
      .then(async (turns) => {
        const last = turns.at(-1);
        if (!last) return;
        const runs = await api.list("listTurnRuns", {
          path: { turn_id: text(last.id) },
        });
        if (!disposed) setRunId(text(runs.at(-1)?.id));
      })
      .catch((error) => notice(error.message));
    return () => {
      disposed = true;
    };
  }, [selectedSessionId, connected, runId]);
  const phases: [string, string[]][] = [
    ["Context", ["context"]],
    ["Plan", ["intent", "plan"]],
    ["Build", ["execute"]],
    ["Verify", ["verify", "fix"]],
    ["Summary", ["response"]],
  ];
  const runPhases = records(run.phases).filter(
    (phase) => !phase.generation || phase.generation === run.generation,
  );
  const scope = {
    session_id: selectedSessionId,
    run_id: runId,
    turn_id: text(run.turn_id),
  };
  return (
    <Localized>
      <div className="conversation-layout">
        <DockLayout
          onConversationHeader={setConversationHeader}
          onSelectConversation={() => selectMain.current?.()}
          conversationSelected={!viewingAgent}
          controller={dock}
          toolbar={
            <Localized>
              <>
                <div className="phase-strip">
                  {phases.map(([label, names]) => {
                    const phase = runPhases
                      .filter((p) => names.includes(text(p.phase)))
                      .at(-1);
                    const status = text(phase?.status);
                    return (
                      <span
                        key={label}
                        className={
                          status === "completed"
                            ? "done"
                            : status === "failed"
                              ? "failed"
                              : status === "started"
                                ? "current"
                                : ""
                        }
                        title={text(phase?.reason)}
                      >
                        {label}
                        {status === "completed" ? (
                          <Glyph name="check" size={13} />
                        ) : status === "failed" ? (
                          <Glyph name="warning" size={13} />
                        ) : status === "skipped" ? (
                          <Glyph name="minus" size={12} />
                        ) : (
                          <i />
                        )}
                      </span>
                    );
                  })}
                </div>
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
                <section className="chat-pane" aria-label="Conversation">
                  <ConversationViewport
                    messages={history}
                    revision={view.revision}
                    data={messages.data}
                    onViewChange={setViewingAgent}
                  >
                    {(changeView) => (
                      <>
                        {!selectedSessionId && pendingInput ? (
                          <PendingConversation input={pendingInput} />
                        ) : !history.length ? (
                          <div className="welcome">
                            <Glyph name="logo" size={42} />
                            <h1>What are we building?</h1>
                            <p>
                              Give your agent a task. Inspect the plan, follow
                              the work, and review every change.
                            </p>
                            {(connecting ||
                              !connected ||
                              !selectedSessionId) && (
                              <div className="welcome-actions">
                                {connecting ? (
                                  <div
                                    className="welcome-connection-status"
                                    role="status"
                                    aria-atomic="true"
                                  >
                                    <ActivityIndicator />
                                    <span>Connecting…</span>
                                  </div>
                                ) : connected ? (
                                  <OpenWorkspaceButton primary />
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
                            key={selectedSessionId}
                            messages={history}
                            invocations={view.invocations}
                            activeTools={activeTools}
                            run={run}
                            onViewChange={changeView}
                            tabsTarget={conversationHeader}
                            registerMainSelect={registerMainSelect}
                            registerAgentSelect={registerAgentSelect}
                            tasks={tasks.rows}
                            onInspectTasks={() => {
                              if (dock.current)
                                showPanel(dock.current, "run", t);
                            }}
                            session={session}
                            onRun={setRunId}
                          />
                        )}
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
                          {view.inputs
                            .filter((input) => input.status === "pending")
                            .map((input) => (
                              <p className="inline-result" key={text(input.id)}>
                                Guidance accepted; waiting for a safe boundary.
                              </p>
                            ))}
                          {run.status === "recovery_required" && (
                            <div className="error-panel">
                              <strong>Recovery required</strong>
                              <p>
                                Reconcile unknown effects before resuming this
                                run.
                              </p>
                              <Button
                                onClick={() => {
                                  if (dock.current)
                                    showPanel(dock.current, "run", t);
                                }}
                              >
                                Review evidence
                              </Button>
                            </div>
                          )}
                          {messages.error && (
                            <p className="error-panel">
                              {messages.error.message}
                            </p>
                          )}
                          <RunFailureNotice run={run} />
                          {!view.loaded && !!messages.row.next_cursor && (
                            <Button
                              onClick={() =>
                                void api
                                  .list("listMessages", {
                                    path: { session_id: selectedSessionId },
                                  })
                                  .then((rows) =>
                                    api.set(
                                      "listMessages",
                                      {
                                        path: { session_id: selectedSessionId },
                                      },
                                      {
                                        ...messages.row,
                                        items: rows,
                                        next_cursor: null,
                                      },
                                    ),
                                  )
                                  .catch((error) => notice(error.message))
                              }
                            >
                              Load more
                            </Button>
                          )}
                        </div>
                      </>
                    )}
                  </ConversationViewport>
                  <div hidden={!!viewingAgent}>
                    <RunActivity
                      run={run}
                      messages={history}
                      streamState={view.streamState}
                      activeTools={activeTools}
                    />
                    {(!selectedSessionId || !!session.id) && (
                      <Composer
                        session={selectedSessionId ? session : draftSettings}
                        run={run}
                        onRun={setRunId}
                        draftKey={draftKey}
                        onSessionCreated={onSessionCreated}
                        onPendingInput={setPendingInput}
                        toolbarTarget={toolbarTarget}
                        onDraftChange={
                          !selectedSessionId ? setDraftSettings : undefined
                        }
                      />
                    )}
                  </div>
                </section>
              </Localized>
            ),
            changes: (
              <div className="dock-changes-panel">
                <ChangesPanel session={session} />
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
            run: (
              <div className="inspector-scroll">
                <RunDetails
                  session={session}
                  run={run}
                  tasks={tasks.rows}
                  taskError={tasks.error}
                  onOpenAgent={(id) => {
                    if (dock.current)
                      showPanel(dock.current, "conversation", t);
                    selectAgent.current?.(id);
                  }}
                />
              </div>
            ),
            output: (
              <RunOutputPanel
                tab="Output"
                session={session}
                run={run}
                events={view.events}
                streamState={view.streamState}
              />
            ),
            processes: (
              <RunOutputPanel
                tab="Processes"
                session={session}
                run={run}
                events={view.events}
              />
            ),
            checkpoints: (
              <RunOutputPanel
                tab="Checkpoints"
                session={session}
                run={run}
                events={view.events}
              />
            ),
          }}
        />
      </div>
    </Localized>
  );
}
