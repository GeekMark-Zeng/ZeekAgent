import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useQuery, useCurrentSession } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { useRunStream } from "../../state/use-run-stream";
import { records, text, number, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton, Tabs, Badge } from "../../ui";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized } from "../../i18n";
import { OpenWorkspaceButton } from "../workspaces/OpenWorkspaceButton";
import { Composer } from "./Composer";
import { MessageView } from "./MessageView";
import { ApprovalCard, QuestionCard } from "./PendingDecisions";
import { ContextPanel } from "./ContextPanel";
import { ChangesPanel } from "../changes/ChangesPanel";
import { RunDetails } from "./RunDetails";
import { OutputDrawer } from "./OutputDrawer";

export function ConversationPage() {
  const session = useCurrentSession();
  const { selectedSessionId } = useClient();
  return <SessionConversation key={selectedSessionId} session={session.row} />;
}
function SessionConversation({ session }: { session: RecordValue }) {
  const {
    api,
    selectedSessionId,
    openAction,
    connected,
    setShowConnection,
    notice,
  } = useClient();
  const [runId, setRunId] = useState(text(session.active_run_id));
  const [inspector, setInspector] = useState(() => innerWidth > 1000);
  const [tab, setTab] = useState(session.workspace_id ? "Changes" : "Context");
  const messages = useQuery(
    "listMessages",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId,
  );
  const runQuery = useQuery("getRun", { path: { run_id: runId } }, !!runId);
  const view = useRunStream(runId);
  const run =
    !view.loaded || number(runQuery.row.version) > number(view.run.version)
      ? runQuery.row
      : view.run;
  const history = view.loaded ? view.messages : messages.rows;
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [showLatest, setShowLatest] = useState(false);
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
  useLayoutEffect(() => {
    if (follow.current && scroll.current)
      scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [view.revision, messages.data]);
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
        <div className="session-toolbar">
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
                      : status === "started"
                        ? "current"
                        : ""
                  }
                  title={text(phase?.reason)}
                >
                  {label}
                  {status === "completed" ? (
                    <Glyph name="check" size={13} />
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
            <IconButton
              icon="sidebar"
              label="Toggle inspector"
              onClick={() => setInspector(!inspector)}
            />
          </div>
        </div>
        <div
          className={`conversation-body ${inspector ? "" : "inspector-hidden"}`}
        >
          <section className="chat-pane" aria-label="Conversation">
            <div
              className="message-scroll"
              ref={scroll}
              onScroll={() => {
                const area = scroll.current;
                if (area) {
                  follow.current =
                    area.scrollHeight - area.scrollTop - area.clientHeight < 90;
                  setShowLatest(!follow.current);
                }
              }}
            >
              {!history.length ? (
                <div className="welcome">
                  <Glyph name="logo" size={42} />
                  <h1>What are we building?</h1>
                  <p>
                    {connected
                      ? "Give your agent a task. Inspect the plan, follow the work, and review every change."
                      : "Connect to CoreService to open your workspace."}
                  </p>
                  {!connected && (
                    <Button primary onClick={() => setShowConnection(true)}>
                      Connect
                    </Button>
                  )}
                  {connected && !selectedSessionId && (
                    <div className="welcome-actions">
                      <OpenWorkspaceButton primary />
                      <Button
                        icon="plus"
                        iconOnly={false}
                        onClick={() =>
                          openAction({ operation: "createSession" })
                        }
                      >
                        New session
                      </Button>
                    </div>
                  )}
                </div>
              ) : (
                history.map((message) => (
                  <MessageView key={text(message.id)} message={message} />
                ))
              )}
              {view.invocations
                .filter((invocation) => invocation.parent_invocation_id)
                .map((invocation) => (
                  <button
                    className="delegation-row"
                    key={text(invocation.id)}
                    onClick={() =>
                      openAction({
                        operation: "getInvocation",
                        options: {
                          path: { invocation_id: text(invocation.id) },
                        },
                      })
                    }
                  >
                    <span className={`status-dot ${text(invocation.status)}`} />
                    <strong>
                      {text(invocation.agent_name) || text(invocation.id)}
                    </strong>
                    <span>{text(invocation.role)}</span>
                    <Badge>{text(invocation.status)}</Badge>
                    <Glyph name="chevron" size={14} />
                  </button>
                ))}
              {view.approvals
                .filter((approval) => approval.status === "pending")
                .map((approval) => (
                  <ApprovalCard key={text(approval.id)} approval={approval} />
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
                  <p>Reconcile unknown effects before resuming this run.</p>
                  <Button
                    onClick={() => {
                      setInspector(true);
                      setTab("Run details");
                    }}
                  >
                    Review evidence
                  </Button>
                </div>
              )}
              {messages.error && (
                <p className="error-panel">{messages.error.message}</p>
              )}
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
                          { path: { session_id: selectedSessionId } },
                          { ...messages.row, items: rows, next_cursor: null },
                        ),
                      )
                      .catch((error) => notice(error.message))
                  }
                >
                  Load more
                </Button>
              )}
            </div>
            {showLatest && (
              <button
                className="jump-latest"
                onClick={() => {
                  follow.current = true;
                  setShowLatest(false);
                  scroll.current?.scrollTo({
                    top: scroll.current.scrollHeight,
                    behavior: "smooth",
                  });
                }}
              >
                <Glyph name="down" size={14} />
                Jump to latest
              </button>
            )}
            {selectedSessionId && !!session.id && (
              <Composer session={session} run={run} onRun={setRunId} />
            )}
          </section>
          {inspector && (
            <aside className="inspector">
              <Tabs
                items={["Changes", "Context", "Run details"]}
                value={tab}
                onChange={setTab}
              />
              {tab === "Changes" ? (
                <ChangesPanel session={session} />
              ) : (
                <div className="inspector-scroll">
                  {tab === "Context" ? (
                    <ContextPanel sessionId={selectedSessionId} />
                  ) : (
                    <RunDetails session={session} run={run} />
                  )}
                </div>
              )}
            </aside>
          )}
        </div>
        <OutputDrawer
          session={session}
          run={run}
          events={view.events}
          streamState={view.streamState}
        />
      </div>
    </Localized>
  );
}
