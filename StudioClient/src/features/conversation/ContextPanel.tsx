import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Badge, Button, Glyph } from "../../ui";
import { DataView } from "../shared/DataView";
import { Localized } from "../../i18n";
import { ContextDiagnostics } from "./ContextDiagnostics";
import { SessionTitleUsage } from "./SessionTitleUsage";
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
  const groups: [string, string][] = [
    ["agent_sources", "System & Agent"],
    ["instruction_sources", "Project instructions"],
    ["message_sources", "Conversation"],
    ["skill_sources", "Skills"],
    ["memory_sources", "Relevant memory"],
  ];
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
        <div className="context-heading">
          <h3>Effective context</h3>
          <Badge>Estimated</Badge>
        </div>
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
              style={{ flex: Math.max(0, maximum - estimated - reserved) }}
            />
          </div>
        )}
        <div className="context-model-settings">
          {sharedWindow && (
            <div>
              <span>Output reservation</span>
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
          Sources included in the last model request. Actual billing may differ.
        </p>
        <ContextDiagnostics diagnostics={records(row.diagnostics)} />
        <div className="context-rows">
          {groups.map(([key, label]) => (
            <div key={key}>
              <Glyph
                name={key === "memory_sources" ? "brain" : "text"}
                size={15}
              />
              <span>{label}</span>
              <span className="source-count">
                {records(row[key]).length} sources
              </span>
            </div>
          ))}
        </div>
        <h4>Source provenance</h4>
        {groups.flatMap(([key, label]) =>
          records(row[key]).map((source) => (
            <details key={`${key}:${text(source.id)}`}>
              <summary>
                {label} · {text(source.id)}
              </summary>
              <DataView value={source} />
            </details>
          )),
        )}
        <h4>Provider usage</h4>
        <DataView value={row.usage} />
        {!invocationId && <SessionTitleUsage sessionId={sessionId} />}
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
