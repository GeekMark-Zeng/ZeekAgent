import { useId, useRef, useState } from "react";
import { request } from "../../bridge/channel-client";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { usePanelVisible } from "../docking/panel-visibility";
import { CheckpointRecoveryPreview } from "./CheckpointRecoveryPreview";
import "./checkpoints.css";

const positions: Record<string, string> = {
  context: "Preparing context",
  intent: "Reviewing the request",
  implementation: "Ready to execute",
  coordination: "Coordinating tasks",
  verification: "Ready for verification",
  repair: "Repairing findings",
  prepare_response: "Preparing the final response",
  response: "Writing the final response",
  conclusion: "Finalizing the response",
  complete: "Execution finished",
  workflow: "Workflow execution",
};

const verdicts = [
  { kind: "passed", icon: "check", label: "{count} passed" },
  { kind: "blocked", icon: "pause", label: "{count} blocked" },
  { kind: "failed", icon: "close", label: "{count} failed" },
] as const;

function checkpointId(item: RecordValue) {
  const ref = record(item.checkpoint_ref);
  return JSON.stringify([
    item.source_run_id,
    item.generation,
    ref.thread_id,
    ref.checkpoint_ns,
    ref.checkpoint_id,
  ]);
}

function checkpointTitle(
  item: RecordValue,
  nodes: string[],
  step: string,
  t: (value: string) => string,
) {
  if (
    item.position === "verification" &&
    typeof item.evidence_round === "number"
  )
    return t("Verification follow-up {round}").replace(
      "{round}",
      String(item.evidence_round),
    );
  if (
    item.position === "workflow" &&
    nodes.length === 1 &&
    item.recorded_node_count === 1
  )
    return t("Saved workflow node: {node}").replace("{node}", nodes[0]);
  const position = text(item.position);
  return Object.hasOwn(positions, position)
    ? t(positions[position])
    : step || t("Saved progress");
}

function CheckpointRow({
  item,
  sessionId,
  expanded,
  latest,
  onToggle,
  dateFormat,
}: {
  item: RecordValue;
  sessionId: string;
  expanded: boolean;
  latest: boolean;
  onToggle: () => void;
  dateFormat: Intl.DateTimeFormat;
}) {
  const t = useTranslation();
  const detailsId = useId();
  const step =
    typeof item.superstep === "number"
      ? t("Step {step}").replace("{step}", String(item.superstep))
      : "";
  const nodes = Array.isArray(item.recorded_nodes)
    ? item.recorded_nodes.filter(
        (value): value is string => typeof value === "string",
      )
    : [];
  const title = checkpointTitle(item, nodes, step, t);
  const at = Date.parse(text(item.saved_at));
  const counts = record(item.outcome_counts);
  const paths = Array.isArray(item.changed_paths)
    ? item.changed_paths.filter((v): v is string => typeof v === "string")
    : [];
  const morePaths =
    typeof item.changed_path_count === "number"
      ? item.changed_path_count - paths.length
      : 0;
  return (
    <li className="checkpoint-entry" data-expanded={expanded}>
      <button
        type="button"
        className="checkpoint-summary"
        aria-expanded={expanded}
        aria-controls={detailsId}
        onClick={onToggle}
      >
        <span className="checkpoint-marker" aria-hidden="true" />
        <span className="checkpoint-labels">
          <span className="checkpoint-title">
            <strong>{title}</strong>
            {latest && <small>{t("Latest save")}</small>}
          </span>
          <span className="checkpoint-meta">
            {Number.isFinite(at) && (
              <time dateTime={text(item.saved_at)}>
                {dateFormat.format(at)}
              </time>
            )}
            {step && step !== title && <span>{step}</span>}
          </span>
        </span>
        <Glyph name="chevron" size={13} className="checkpoint-chevron" />
      </button>
      <div id={detailsId} hidden={!expanded} className="checkpoint-details">
        {expanded && (
          <>
            <div className="checkpoint-facts">
              {Object.keys(counts).length > 0 && (
                <div className="checkpoint-verdicts">
                  <h4>{t("Recorded verification")}</h4>
                  <ul>
                    {verdicts.map(
                      ({ kind, icon, label }) =>
                        typeof counts[kind] === "number" && (
                          <li
                            key={kind}
                            className={`checkpoint-verdict ${kind}`}
                          >
                            <Glyph name={icon} size={14} />
                            {t(label).replace("{count}", String(counts[kind]))}
                          </li>
                        ),
                    )}
                  </ul>
                </div>
              )}
              {paths.length > 0 && (
                <div className="checkpoint-paths">
                  <h4>{t("Recorded changes")}</h4>
                  <ul>
                    {paths.map((path) => (
                      <li key={path}>
                        <Glyph name="file" size={13} />
                        <code>{path}</code>
                      </li>
                    ))}
                  </ul>
                  {morePaths > 0 && (
                    <small>
                      {t("And {count} more paths").replace(
                        "{count}",
                        String(morePaths),
                      )}
                    </small>
                  )}
                </div>
              )}
              {nodes.length > 0 && (
                <div className="checkpoint-paths">
                  <h4>
                    {t("Recorded workflow nodes ({count})").replace(
                      "{count}",
                      String(item.recorded_node_count),
                    )}
                  </h4>
                  <ul>
                    {nodes.map((name, index) => (
                      <li key={index}>
                        <code>{name}</code>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <div className="checkpoint-entry-actions">
              <details className="checkpoint-identifiers">
                <summary>{t("Technical details")}</summary>
                <dl>
                  <dt>{t("Checkpoint ID")}</dt>
                  <dd>
                    <code>
                      {text(record(item.checkpoint_ref).checkpoint_id)}
                    </code>
                  </dd>
                  <dt>{t("Source run")}</dt>
                  <dd>
                    <code>{text(item.source_run_id)}</code>
                  </dd>
                  {typeof item.generation === "number" && (
                    <>
                      <dt>{t("Generation")}</dt>
                      <dd>{item.generation}</dd>
                    </>
                  )}
                </dl>
              </details>
              <CheckpointRecoveryPreview
                checkpoint={item}
                sessionId={sessionId}
              />
            </div>
          </>
        )}
      </div>
    </li>
  );
}

export function CheckpointsPanel({ sessionId }: { sessionId: string }) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const { api, connected } = useClient();
  const visible = usePanelVisible();
  const options = { path: { session_id: sessionId } };
  const list = useQuery("listCheckpoints", options, !!sessionId && visible);
  const [selection, setSelection] = useState<string | null | undefined>();
  const [loadingMore, setLoadingMore] = useState(false);
  const [pageError, setPageError] = useState("");
  const pending = useRef(false);
  const groups = new Map<string, RecordValue[]>();
  for (const row of list.rows) {
    const source = text(row.source_run_id);
    if (!groups.has(source)) groups.set(source, []);
    groups.get(source)!.push(row);
  }
  const firstId = list.rows[0] ? checkpointId(list.rows[0]) : "";
  const active = selection === undefined ? firstId : selection;
  const dateFormat = new Intl.DateTimeFormat(preferences.language, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  });
  const more = text(list.row.next_cursor);
  const loadNext = async () => {
    if (!more || pending.current) return;
    pending.current = true;
    setLoadingMore(true);
    setPageError("");
    const base = list.data;
    const key = api.key("listCheckpoints", options);
    try {
      const page = record(
        (
          await request("listCheckpoints", {
            ...options,
            query: {
              cursor: more,
              snapshot_cursor: text(list.row.snapshot_cursor),
            },
          })
        ).data,
      );
      if (
        api.snapshot(key).data === base &&
        page.snapshot_cursor === list.row.snapshot_cursor
      )
        api.set("listCheckpoints", options, {
          ...page,
          items: [...list.rows, ...records(page.items)],
        });
    } catch (error) {
      setPageError(error instanceof Error ? error.message : String(error));
    } finally {
      pending.current = false;
      setLoadingMore(false);
    }
  };
  return (
    <section className="checkpoint-panel" aria-label={t("Checkpoints")}>
      <div className="checkpoint-catalog">
        <header className="checkpoint-heading">
          <Glyph name="history" size={20} />
          <h2>{t("Recovery timeline")}</h2>
          {list.rows.length > 0 && (
            <span>
              {t("{count} checkpoints").replace(
                "{count}",
                String(list.rows.length) + (more ? "+" : ""),
              )}
            </span>
          )}
        </header>
        {list.error || pageError ? (
          <div className="checkpoint-feedback" role="alert">
            <p>{pageError || list.error?.message}</p>
            <button
              type="button"
              onClick={() => {
                setPageError("");
                void list.reload().catch(() => {});
              }}
            >
              {t("Retry")}
            </button>
          </div>
        ) : null}
        {!list.rows.length && !list.error && (
          <p className="checkpoint-empty" role="status">
            {t(
              !sessionId
                ? "Select a session to view its checkpoints."
                : !connected
                  ? "Waiting for service connection."
                  : list.loading || !list.loaded
                    ? "Loading checkpoints…"
                    : "This session has no saved checkpoints yet.",
            )}
          </p>
        )}
        {[...groups].map(([source, rows]) => (
          <section className="checkpoint-task" key={source}>
            <header>
              <span className="checkpoint-task-label">
                <Glyph name="chat" size={14} />
                {typeof rows[0].turn_number === "number"
                  ? t("Task {number}").replace(
                      "{number}",
                      String(rows[0].turn_number),
                    )
                  : t("Task")}
              </span>
              {text(rows[0].task_excerpt) && (
                <h3>{text(rows[0].task_excerpt)}</h3>
              )}
            </header>
            <ol>
              {rows.map((row) => {
                const id = checkpointId(row);
                return (
                  <CheckpointRow
                    key={id}
                    item={row}
                    sessionId={sessionId}
                    expanded={active === id}
                    latest={id === firstId}
                    dateFormat={dateFormat}
                    onToggle={() => setSelection(active === id ? null : id)}
                  />
                );
              })}
            </ol>
          </section>
        ))}
        {more && (
          <button
            type="button"
            className="checkpoint-more"
            disabled={!connected || loadingMore}
            onClick={() => void loadNext()}
          >
            {t(loadingMore ? "Loading checkpoints…" : "Load older checkpoints")}
          </button>
        )}
      </div>
    </section>
  );
}
