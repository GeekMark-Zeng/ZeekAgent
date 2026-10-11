import { useId, useState } from "react";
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
import {
  ContextOwnerListError,
  ContextOwnerPicker,
  contextOwnerTabId,
  useContextOwners,
} from "./ContextOwnerPicker";
import { mainContextInvocation } from "./context-owners";
import { resourceUnavailable } from "../../state/resource-errors";

const emptyRows: RecordValue[] = [];
interface ContextPanelProps {
  sessionId: string;
  invocationId?: string;
  invocations?: RecordValue[];
  messages?: RecordValue[];
}

export function ContextPanel(props: ContextPanelProps) {
  return (
    <AgentContextPanel
      key={`${props.sessionId}:${props.invocationId || ""}`}
      {...props}
    />
  );
}

function AgentContextPanel({
  sessionId,
  invocationId,
  invocations = emptyRows,
  messages = emptyRows,
}: ContextPanelProps) {
  const { openAction, connected } = useClient();
  const panelId = useId();
  const [selected, setSelected] = useState(
    invocationId === mainContextInvocation(invocations)
      ? ""
      : invocationId || "",
  );
  const owners = useContextOwners(invocations, messages, selected);
  const known = Object.values(owners.known);
  const mainId =
    mainContextInvocation(invocations) || mainContextInvocation(known);
  const displayId = selected || mainId;
  // Session-level mutations use the session revision, never an invocation snapshot's revision.
  const sessionContext = useQuery(
    "getSessionContext",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  const context = useQuery(
    "getInvocationContext",
    { path: { invocation_id: displayId } },
    !!sessionId && !!displayId,
  );
  const row = context.row;
  const captured =
    !!displayId &&
    context.loaded &&
    !context.error &&
    Object.keys(row).length > 0 &&
    row.kind !== "projection";
  const sessionReady =
    sessionContext.loaded &&
    !sessionContext.error &&
    typeof sessionContext.row.version === "number";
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
        headers: versionHeaders(
          sessionContext.row,
          sessionContext.response?.headers.etag,
        ),
      },
      initial: {
        expected_context_version: sessionContext.row.version,
        ...body,
      },
    });
  return (
    <Localized>
      <div className="context-panel">
        <ContextOwnerPicker
          invocations={known}
          selected={selected}
          mainId={mainId}
          onChange={setSelected}
          panelId={panelId}
        />
        <div
          className="context-owner-content"
          role="tabpanel"
          id={panelId}
          aria-labelledby={contextOwnerTabId(panelId, selected)}
          tabIndex={0}
        >
          {owners.failed && <ContextOwnerListError retry={owners.retry} />}
          {!captured && (
            <section
              className="context-state"
              role={
                context.error && !resourceUnavailable(context.error)
                  ? "alert"
                  : "status"
              }
            >
              <p>
                {context.error
                  ? resourceUnavailable(context.error)
                    ? "No recorded context is available for this Agent."
                    : "Unable to load this Agent's context."
                  : !displayId
                    ? "Main Agent context is not available yet."
                    : row.kind === "projection" || context.loaded
                      ? "This Agent has not sent a model request yet."
                      : connected
                        ? "Loading Agent context…"
                        : "Connect to load this Agent's context."}
              </p>
              {!!displayId && context.error && (
                <Button
                  icon="refresh"
                  onClick={() => void context.reload().catch(() => {})}
                >
                  Retry
                </Button>
              )}
            </section>
          )}
          {captured && (
            <>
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
                  {typeof estimated === "number"
                    ? estimated.toLocaleString()
                    : "—"}
                  <span>
                    {" "}
                    /{" "}
                    {typeof maximum === "number"
                      ? maximum.toLocaleString()
                      : "—"}{" "}
                    tokens
                  </span>
                </div>
                <p className="muted small">
                  {sharedWindow
                    ? "Shared context window"
                    : "Available input budget"}
                </p>
                {typeof estimated === "number" &&
                  typeof maximum === "number" && (
                    <div className="context-meter">
                      <div
                        className="blue"
                        style={{ flex: Math.min(estimated, maximum) }}
                      />
                      {reserved > 0 && (
                        <div
                          className="context-output-reserved"
                          style={{
                            flex: Math.min(
                              reserved,
                              Math.max(0, maximum - estimated),
                            ),
                          }}
                        />
                      )}
                      <div
                        className="context-available"
                        style={{
                          flex: Math.max(0, maximum - estimated - reserved),
                        }}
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
                  Reported by the provider for this request; separate from the
                  input estimate above.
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
                {!selected && <SessionTitleUsage sessionId={sessionId} />}
              </section>
              {!selected && (
                <div className="actions">
                  <Button
                    icon="sparkle"
                    disabled={!sessionReady}
                    onClick={() =>
                      action("compressContext", { action: "preview" })
                    }
                  >
                    Preview compression
                  </Button>
                  <Button
                    icon="trash"
                    disabled={!sessionReady}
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
            </>
          )}
        </div>
      </div>
    </Localized>
  );
}
