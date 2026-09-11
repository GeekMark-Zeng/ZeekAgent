import { useQuery, useCurrentSession } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { record, records, text } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { MarkdownMessage } from "../../MarkdownMessage";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized } from "../../i18n";
export function ConversationPage() {
  const { selectedSessionId, openAction, connected, setShowConnection } =
    useClient();
  const session = useCurrentSession();
  const messages = useQuery(
    "listMessages",
    { path: { session_id: selectedSessionId } },
    !!selectedSessionId,
  );
  return (
    <Localized>
      <div className="conversation-layout">
        <div className="session-toolbar">
          <div className="phase-strip">
            {["Context", "Plan", "Build", "Verify", "Summary"].map((phase) => (
              <span key={phase}>
                {phase}
                <i />
              </span>
            ))}
          </div>
          <div className="actions">
            <IconButton
              icon="fork"
              label="Fork this session"
              onClick={() =>
                openAction({
                  operation: "previewFork",
                  options: { path: { session_id: selectedSessionId } },
                })
              }
            />
            <OperationMenu
              groups={["Sessions", "Runs", "Context", "Exports"]}
              scope={{
                session_id: selectedSessionId,
                run_id: text(session.row.active_run_id),
              }}
            />
          </div>
        </div>
        <div className="conversation-body">
          <section className="chat-pane">
            <div className="message-scroll">
              {messages.rows.length ? (
                messages.rows.map((message) => (
                  <article
                    className={`message ${text(message.role)}`}
                    key={text(message.id)}
                  >
                    <div className={`avatar ${text(message.role)}`}>
                      <Glyph
                        name={message.role === "user" ? "person" : "logo"}
                      />
                    </div>
                    <div className="message-body">
                      <header>
                        <strong>
                          {message.role === "user"
                            ? "You"
                            : text(message.agent_name, "ZeekAgent")}
                        </strong>
                      </header>
                      {records(message.content_blocks).map((block, i) => (
                        <MarkdownMessage
                          key={text(block.block_id) || i}
                          text={text(block.text)}
                          streaming={message.status === "streaming"}
                        />
                      ))}
                    </div>
                  </article>
                ))
              ) : (
                <div className="welcome">
                  <Glyph name="logo" size={42} />
                  <h1>What are we building?</h1>
                  <p>
                    {connected
                      ? "Give your agent a task. Inspect the plan, follow the work, and review every change."
                      : "Connect to CoreService to open your workspace."}
                  </p>
                  <Button
                    primary
                    onClick={() =>
                      connected
                        ? openAction({ operation: "createSession" })
                        : setShowConnection(true)
                    }
                  >
                    {connected ? "New session" : "Connect"}
                  </Button>
                </div>
              )}
            </div>
            {selectedSessionId && (
              <div className="composer">
                <Button
                  primary
                  icon="send"
                  onClick={() =>
                    openAction({
                      operation: "createTurn",
                      options: { path: { session_id: selectedSessionId } },
                    })
                  }
                >
                  Send message
                </Button>
              </div>
            )}
          </section>
          <aside className="inspector">
            <div className="tabs">
              <button className="active">Changes</button>
              <button>Context</button>
              <button>Run details</button>
            </div>
            <p className="empty">
              Select a run to inspect its changes and context.
            </p>
          </aside>
        </div>
        <div className="output-drawer">
          <div className="output-tabs">Output</div>
        </div>
      </div>
    </Localized>
  );
}
