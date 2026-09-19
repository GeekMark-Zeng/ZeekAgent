import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Badge, Button } from "../../ui";
import { DataView } from "../shared/DataView";
import { Localized } from "../../i18n";
import { ContextDiagnostics } from "./ContextDiagnostics";
import { SessionTitleUsage } from "./SessionTitleUsage";
import { ContextSources } from "./ContextSources";
export function ContextPanel({
  sessionId,
  invocationId,
}: {
  sessionId: string;
  invocationId?: string;
}) {
  const { openAction } = useClient();
  const context = useQuery(
    invocationId ? "getInvocationContext" : "getSessionContext",
    {
      path: invocationId
        ? { invocation_id: invocationId }
        : { session_id: sessionId },
    },
    !!sessionId,
  );
  const row = context.row;
  const estimated = row.estimated_input_tokens;
  const sharedWindow = typeof row.context_window_tokens === "number";
  const maximum = sharedWindow
    ? row.context_window_tokens
    : row.max_input_tokens;
  const reserved =
    sharedWindow && typeof row.max_output_tokens === "number"
      ? row.max_output_tokens
      : 0;
  const action = (
    operation: "compressContext" | "clearContext",
    body: RecordValue,
  ) =>
    openAction({
      operation,
      options: {
        path: { session_id: sessionId },
        headers: versionHeaders(row, context.response?.headers.etag),
      },
      initial: { expected_context_version: row.version, ...body },
    });
  return (
    <Localized>
      <div className="context-panel">
        <section className="context-overview">
          <div className="context-heading">
            <h3>Effective context</h3>
            <Badge>Estimated</Badge>
          </div>
          {!!row.model_ref && (
            <p className="context-model-name" data-no-i18n>
              {text(row.model_ref)}
            </p>
          )}
          <div className="context-total">
            {typeof estimated === "number" ? estimated.toLocaleString() : "—"}
            <span>
              {" "}
              / {typeof maximum === "number"
                ? maximum.toLocaleString()
                : "—"}{" "}
              tokens
            </span>
          </div>
          <p className="muted small">
            {sharedWindow ? "Shared context window" : "Available input budget"}
          </p>
          {typeof estimated === "number" && typeof maximum === "number" && (
            <div className="context-meter">
              <div
                className="blue"
                style={{ flex: Math.min(estimated, maximum) }}
              />
              {reserved > 0 && (
                <div
                  className="context-output-reserved"
                  style={{
                    flex: Math.min(reserved, Math.max(0, maximum - estimated)),
                  }}
                />
              )}
              <div
                className="context-available"
                style={{ flex: Math.max(0, maximum - estimated - reserved) }}
              />
            </div>
          )}
          <div className="context-meter-legend">
            <span className="input">Input used</span>
            {sharedWindow && (
              <span className="reserved">Output reservation</span>
            )}
            <span className="available">Available</span>
          </div>
          <div className="context-model-settings">
            {sharedWindow && (
              <div>
                <span>Maximum output tokens</span>
                <strong>
                  {typeof row.max_output_tokens === "number"
                    ? row.max_output_tokens.toLocaleString()
                    : "—"}
                </strong>
              </div>
            )}
            <div>
              <span>Requested reasoning effort</span>
              <strong data-no-i18n={!!row.reasoning_effort}>
                {text(row.reasoning_effort) || "Not specified"}
              </strong>
            </div>
          </div>
          <p className="muted small">
            {row.kind === "projection"
              ? "Context prepared for a future request. It has not been sent to a model yet."
              : "Sources included in the last model request. Actual billing may differ."}
          </p>
        </section>
        <ContextDiagnostics diagnostics={records(row.diagnostics)} />
        <ContextSources context={row} />
        <section className="context-diagnostic-card context-billing">
          <h4>Provider usage</h4>
          <p className="muted small">
            Reported by the provider for this request; separate from the input
            estimate above.
          </p>
          <dl className="context-facts">
            {[
              ["input_tokens", "Input tokens"],
              ["output_tokens", "Output tokens"],
              ["total_tokens", "Total tokens"],
            ].map(([key, label]) => (
              <div key={key}>
                <dt>{label}</dt>
                <dd>
                  {typeof record(row.usage)[key] === "number"
                    ? record(row.usage)[key]!.toLocaleString()
                    : "—"}
                </dd>
              </div>
            ))}
          </dl>
          <details>
            <summary>Usage details</summary>
            <DataView value={row.usage} />
          </details>
          {!invocationId && <SessionTitleUsage sessionId={sessionId} />}
        </section>
        {!invocationId && (
          <div className="actions">
            <Button
              icon="sparkle"
              disabled={!context.loaded}
              onClick={() => action("compressContext", { action: "preview" })}
            >
              Preview compression
            </Button>
            <Button
              icon="trash"
              disabled={!context.loaded}
              onClick={() => action("clearContext", {})}
            >
              Clear context
            </Button>
          </div>
        )}
        {records(row.diagnostics).length > 0 && (
          <details className="context-raw-diagnostics">
            <summary>All diagnostics</summary>
            <DataView value={row.diagnostics} />
          </details>
        )}
      </div>
    </Localized>
  );
}
