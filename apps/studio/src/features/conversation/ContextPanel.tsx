import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Badge, Button, Glyph } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import type { ContextOwnerState } from "./ContextOwner";
import { RunMetrics } from "./RunMetrics";
import { WorkingSources } from "./ContextSources";

interface ContextPanelProps {
  sessionId: string;
  invocationId?: string;
  invocations?: RecordValue[];
  messages?: RecordValue[];
  owner?: ContextOwnerState;
}

function amount(value: unknown) {
  return typeof value === "number" ? value.toLocaleString() : "—";
}

export function ContextPanel({ sessionId }: ContextPanelProps) {
  const { openAction } = useClient();
  const context = useQuery(
    "getSessionContextWindow",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  // Mutation preconditions still use the observed session revision.
  const observed = useQuery(
    "getSessionContext",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  const row = context.row;
  const ready = context.loaded && !context.error && row.status === "ready";
  const canChange =
    observed.loaded &&
    !observed.error &&
    typeof observed.row.version === "number";
  const used =
    typeof row.estimated_input_tokens === "number"
      ? row.estimated_input_tokens
      : 0;
  const total =
    typeof row.context_window_tokens === "number"
      ? row.context_window_tokens
      : 0;
  const reserve =
    row.context_window_kind !== "input" &&
    typeof row.output_reserve_tokens === "number"
      ? row.output_reserve_tokens
      : 0;
  const action = (
    operation: "compressContext" | "clearContext",
    body: RecordValue,
  ) =>
    openAction({
      operation,
      options: {
        path: { session_id: sessionId },
        headers: versionHeaders(observed.row, observed.response?.headers.etag),
      },
      initial: { expected_context_version: observed.row.version, ...body },
    });
  return (
    <Localized>
      <div className="context-panel">
        {!sessionId ? (
          <section
            className="context-empty"
            aria-label="Session context window"
          >
            <div className="context-empty-icon">
              <Glyph name="graph" size={24} />
            </div>
            <h3>Session context window</h3>
            <p>Start a session to view its context window.</p>
            <div className="context-empty-preview" aria-hidden="true">
              <i />
              <i />
              <i />
            </div>
            <p className="small muted">
              Track retained context and available space as your session grows.
            </p>
          </section>
        ) : (
          <>
            <section className="context-overview">
              <div className="context-heading">
                <h3>Session context window</h3>
                <Badge>Estimated</Badge>
              </div>
              {!!row.model_ref && (
                <p className="context-model-name" data-no-i18n>
                  {text(row.model_ref)}
                </p>
              )}
              {!ready ? (
                <div
                  className="context-state"
                  role={context.error ? "alert" : "status"}
                >
                  <p>
                    {!sessionId
                      ? "Start a session to view its context window."
                      : context.error
                        ? "Unable to load the session window."
                        : context.loaded
                          ? "The session window is not available yet."
                          : "Loading session window..."}
                  </p>
                  {!!sessionId && (
                    <Button
                      icon="refresh"
                      onClick={() => void context.reload().catch(() => {})}
                    >
                      Retry
                    </Button>
                  )}
                </div>
              ) : (
                <>
                  <div className="context-total">
                    {amount(row.estimated_input_tokens)}
                    <span> / {amount(row.context_window_tokens)} tokens</span>
                  </div>
                  <p className="muted small">
                    Retained session, instructions and tools
                  </p>
                  <div
                    className="context-meter"
                    role="meter"
                    aria-label="Session context window"
                    aria-valuemin={0}
                    aria-valuemax={total}
                    aria-valuenow={Math.min(used, total)}
                  >
                    <div
                      className="blue"
                      style={{ flex: Math.min(used, total) }}
                    />
                    <div
                      className="context-available"
                      style={{ flex: Math.max(0, total - used - reserve) }}
                    />
                    <div
                      className="context-output-reserved"
                      style={{
                        flex: Math.min(reserve, Math.max(0, total - used)),
                      }}
                    />
                  </div>
                  <div className="context-meter-legend">
                    <span className="input">Input used</span>
                    <span className="available">Available</span>
                    {row.context_window_kind !== "input" && (
                      <span className="reserved">Output reservation</span>
                    )}
                  </div>
                  <div className="context-model-settings">
                    <div>
                      <span>Remaining input space</span>
                      <strong>{amount(row.remaining_tokens)} tokens</strong>
                    </div>
                    <div>
                      <span>Input capacity</span>
                      <strong>
                        {amount(row.input_capacity_tokens)} tokens
                      </strong>
                    </div>
                    {row.automatic_compression === true && (
                      <div>
                        <span>Estimated compaction point</span>
                        <strong>
                          {amount(row.compression_threshold_tokens)} tokens
                        </strong>
                      </div>
                    )}
                    <div>
                      <span>
                        {row.context_window_kind === "input"
                          ? "Model output ceiling"
                          : "Output reservation"}
                      </span>
                      <strong>
                        {amount(row.output_reserve_tokens)} tokens
                      </strong>
                    </div>
                  </div>
                  <p className="muted small">
                    {row.automatic_compression
                      ? "Compaction anticipates new evidence and counting uncertainty. The estimate changes as the task progresses."
                      : "Automatic compression is disabled."}
                  </p>
                  <p className="muted small">
                    The current task's retained context, including reusable
                    summaries. This is not one request's input or cumulative
                    Token usage.
                  </p>
                </>
              )}
            </section>
            {ready && (
              <section className="context-diagnostic-card">
                <h4>Window composition</h4>
                <dl className="context-facts">
                  {[
                    ["conversation_tokens", "Session and summaries"],
                    ["system_tokens", "System instructions"],
                    ["tool_tokens", "Tool definitions"],
                    ["error_margin_tokens", "Counting uncertainty"],
                    ["expected_growth_tokens", "Expected context growth"],
                  ].map(([key, label]) => (
                    <div key={key}>
                      <dt>{label}</dt>
                      <dd>{amount(row[key])}</dd>
                    </div>
                  ))}
                </dl>
                <p className="muted small">
                  History is measured locally. Instruction and tool overhead
                  uses the latest execution envelope; retrieval and model
                  changes may alter the next input.
                </p>
                {row.overhead_observed === false && (
                  <p className="muted small">
                    Instruction and tool overhead will be available after an
                    execution request.
                  </p>
                )}
              </section>
            )}
            {context.loaded &&
              !context.error &&
              row.session_id === sessionId &&
              !!row.run_id && (
                <RunMetrics
                  runId={text(row.run_id)}
                  version={Number(row.context_version)}
                />
              )}
            {ready &&
              observed.loaded &&
              !observed.error &&
              row.session_id === sessionId &&
              observed.row.session_id === sessionId &&
              observed.row.version === row.context_version &&
              observed.row.context_epoch === row.context_epoch && (
                <WorkingSources context={observed.row} />
              )}
            {records(row.diagnostics)
              .filter(
                (item) =>
                  item.severity === "warning" || item.severity === "error",
              )
              .map((item, index) => (
                <p key={index} className="muted small">
                  {text(item.message)}
                </p>
              ))}
            <div className="actions">
              <Button
                icon="sparkle"
                disabled={!canChange}
                onClick={() => action("compressContext", { action: "preview" })}
              >
                Preview compression
              </Button>
              <Button
                icon="trash"
                disabled={!canChange}
                onClick={() => action("clearContext", {})}
              >
                Clear context
              </Button>
            </div>
          </>
        )}
      </div>
    </Localized>
  );
}
