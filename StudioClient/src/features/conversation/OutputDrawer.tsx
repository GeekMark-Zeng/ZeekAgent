import { useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  text,
  record,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Button, Glyph, IconButton, Tabs, Badge } from "../../ui";
import { Localized } from "../../i18n";
import type { ServiceEvent } from "../../bridge/protocol";
export function OutputDrawer({
  session,
  run,
  events,
  streamState,
}: {
  session: RecordValue;
  run: RecordValue;
  events: ServiceEvent[];
  streamState: string;
}) {
  const [tab, setTab] = useState("Output");
  const [expanded, setExpanded] = useState(true);
  const { openAction, api, notice } = useClient();
  const runId = text(run.id);
  const processes = useQuery(
    "listRunProcesses",
    { path: { run_id: runId } },
    !!runId && tab === "Processes",
  );
  const checkpoints = useQuery(
    "listCheckpoints",
    { path: { session_id: text(session.id) } },
    !!session.id && tab === "Checkpoints",
  );
  const preview = async (checkpoint: RecordValue) => {
    try {
      const sourceId = text(checkpoint.source_run_id) || runId;
      const source = record(
        await api.read("getRun", { path: { run_id: sourceId } }, true),
      );
      openAction({
        operation: "previewResume",
        options: {
          path: { run_id: sourceId },
          headers: versionHeaders(source),
        },
        initial: {
          expected_generation: source.generation,
          checkpoint_ref: checkpoint.checkpoint_ref,
        },
      });
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <Localized>
      <section className={`output-drawer ${expanded ? "" : "collapsed"}`}>
        <div className="output-header">
          <Tabs
            items={["Output", "Processes", "Checkpoints"]}
            value={tab}
            onChange={(value) => {
              setTab(value);
              setExpanded(true);
            }}
          />
          <div className="actions">
            <span className={`status-dot ${text(run.status, "idle")}`} />
            <span className="small">{text(run.status) || streamState}</span>
            <IconButton
              icon={expanded ? "caret" : "chevron"}
              label="Toggle output drawer"
              onClick={() => setExpanded(!expanded)}
            />
          </div>
        </div>
        {expanded && (
          <div className="output-content">
            {tab === "Output" ? (
              <>
                {events
                  .filter((event) => !event.type.endsWith(".delta"))
                  .slice(-200)
                  .map((event) => (
                    <div className="log-line" key={event.event_id}>
                      <time>
                        {new Date(event.timestamp).toLocaleTimeString()}
                      </time>
                      <span>
                        {event.type} ·{" "}
                        {text(event.payload.text) ||
                          text(event.payload.status) ||
                          text(event.payload.phase) ||
                          text(event.payload.reason)}
                      </span>
                    </div>
                  ))}
                {runId && (
                  <button
                    className="log-download"
                    onClick={() =>
                      openAction({
                        operation: "listRunArtifacts",
                        options: { path: { run_id: runId } },
                      })
                    }
                  >
                    Download full output
                  </button>
                )}
              </>
            ) : tab === "Processes" ? (
              <>
                {processes.rows.map((process) => (
                  <div className="process-line" key={text(process.id)}>
                    <Glyph name="terminal" />
                    <div>
                      <strong>
                        {text(process.command) || text(process.id)}
                      </strong>
                      <p>{text(process.status)}</p>
                    </div>
                    <Button
                      icon="stop"
                      disabled={["exited", "stopped", "failed"].includes(
                        text(process.status),
                      )}
                      onClick={() =>
                        openAction({
                          operation: "stopProcess",
                          options: {
                            path: { process_id: text(process.id) },
                            headers: versionHeaders(process),
                          },
                          initial: {
                            expected_version: process.version,
                            expected_generation: process.generation ?? null,
                            reason: "Stopped from Studio",
                          },
                        })
                      }
                    >
                      Stop process
                    </Button>
                    <Button
                      icon="file"
                      onClick={() =>
                        openAction({
                          operation: "getProcess",
                          options: { path: { process_id: text(process.id) } },
                        })
                      }
                    >
                      Details
                    </Button>
                  </div>
                ))}
              </>
            ) : (
              <>
                {checkpoints.rows.map((checkpoint, index) => (
                  <div
                    className="checkpoint-line"
                    key={text(checkpoint.id) || index}
                  >
                    <Glyph name="clock" />
                    <span>
                      {text(record(checkpoint.checkpoint_ref).checkpoint_id) ||
                        text(checkpoint.id)}{" "}
                      · {text(checkpoint.reason)}
                    </span>
                    <Badge>
                      {checkpoint.recoverable ? "Recoverable" : "Unavailable"}
                    </Badge>
                    <Button
                      icon="play"
                      disabled={!checkpoint.recoverable || !runId}
                      onClick={() => void preview(checkpoint)}
                    >
                      Preview replay
                    </Button>
                  </div>
                ))}
              </>
            )}
          </div>
        )}
      </section>
    </Localized>
  );
}
