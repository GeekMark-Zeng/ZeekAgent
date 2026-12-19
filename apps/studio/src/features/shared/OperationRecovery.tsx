import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient, type ConversationSource } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, text } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { toolPresentation } from "../conversation/tool-presentation";
import { PageMessage, Pager, useCursorPage } from "./CursorPage";
import { ReconcileOperationButton } from "./ResourceDecisions";
import "./operation-recovery.css";

export type OperationSource = Extract<
  ConversationSource,
  { kind: "operation" }
>;

export function useRecoveryPage(sessionId: string, runId: string) {
  return useCursorPage(
    "listRunUnknownOperations",
    {},
    { session_id: sessionId, run_id: runId },
    !!sessionId && !!runId,
  );
}

export function PendingOperationLinks({
  page,
  runId,
  onOpen,
}: {
  page: ReturnType<typeof useRecoveryPage>;
  runId: string;
  onOpen: (source: OperationSource) => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const epoch = text(page.row.database_epoch);
  return (
    <div className="recovery-operation-list">
      <PageMessage page={page} empty="No operations need reconciliation." />
      {!page.error &&
        page.rows.map((row) => {
          const id = text(row.id),
            instant = text(row.created_at);
          const [label, icon] = toolPresentation(text(row.tool) || "Operation");
          return (
            <button
              key={id}
              type="button"
              className="recovery-operation-link"
              data-operation-id={id}
              disabled={!epoch}
              title={id}
              onClick={() =>
                onOpen({
                  kind: "operation",
                  id,
                  runId,
                  generation: number(row.generation),
                  version: number(row.version),
                  digest: text(row.action_digest),
                  databaseEpoch: epoch,
                })
              }
            >
              <Glyph name={icon} size={15} />
              <span>
                <strong>{t(label)}</strong>
                <small>
                  {instant && (
                    <time dateTime={instant}>
                      {new Date(instant).toLocaleString(preferences.language, {
                        month: "short",
                        day: "numeric",
                        hour: "2-digit",
                        minute: "2-digit",
                        second: "2-digit",
                        hourCycle: "h23",
                      })}
                    </time>
                  )}
                  <code data-no-i18n>{id.slice(-8)}</code>
                </small>
              </span>
              <Glyph name="chevron" size={13} />
            </button>
          );
        })}
      <Pager page={page} />
    </div>
  );
}

export function RecoveryOperationDetail({
  sessionId,
  source,
}: {
  sessionId: string;
  source: OperationSource;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const options = {
    path: {
      session_id: sessionId,
      run_id: source.runId,
      operation_id: source.id,
    },
    query: {
      database_epoch: source.databaseEpoch,
      generation: source.generation,
      version: source.version,
      action_digest: source.digest,
    },
  };
  const key = api.key("getRunUnknownOperation", options);
  const query = useQuery("getRunUnknownOperation", options);
  useEffect(
    () => () => api.evict("getRunUnknownOperation", options),
    [api, key],
  );
  const operation = query.row;
  const matches =
    !query.error &&
    operation.id === source.id &&
    operation.run_id === source.runId &&
    operation.generation === source.generation &&
    operation.version === source.version &&
    operation.action_digest === source.digest &&
    operation.status === "unknown";
  const action = record(operation.normalized_action);
  const browser =
    action.tool === "run_validation" &&
    action.validation_backend === "playwright_sdk" &&
    action.execution_scope === "readonly_snapshot" &&
    ["chromium", "webkit"].includes(text(action.browser_engine));
  const target =
    (browser && text(record(action.browser_scenario).entry_path)) ||
    text(record(operation.target).path) ||
    text(record(action.arguments).path);
  const [label, icon] = toolPresentation(
    browser
      ? "run_browser"
      : text(action.tool) || text(action.kind) || "Operation",
  );
  const [expanded, setExpanded] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const focused = useRef(false);
  useLayoutEffect(() => {
    if (focused.current || (!query.loaded && !query.error) || !panel.current)
      return;
    focused.current = true;
    panel.current.focus({ preventScroll: true });
    panel.current.scrollIntoView?.({ block: "center" });
  }, [query.loaded, query.error]);
  return (
    <section
      className="recovery-operation-detail"
      ref={panel}
      tabIndex={-1}
      aria-label={t("Referenced operation")}
    >
      {matches ? (
        <>
          <header>
            <Glyph name={icon} size={18} />
            <strong>{t(label)}</strong>
            <span>{t("Unknown effect")}</span>
          </header>
          {target && (
            <code className="recovery-operation-path" data-no-i18n>
              {target}
            </code>
          )}
          <details onToggle={(event) => setExpanded(event.currentTarget.open)}>
            <summary>{t("Recorded action")}</summary>
            {expanded && (
              <>
                <code data-no-i18n>{source.id}</code>
                <pre data-no-i18n>
                  {JSON.stringify(
                    { action, target: operation.target },
                    null,
                    2,
                  )}
                </pre>
              </>
            )}
          </details>
          <ReconcileOperationButton
            operation={operation}
            sessionId={sessionId}
            databaseEpoch={source.databaseEpoch}
          />
        </>
      ) : (
        <p role="status">
          {t(
            query.error?.message ||
              (query.loaded
                ? "This operation is no longer pending at this version."
                : "Loading…"),
          )}
        </p>
      )}
    </section>
  );
}
