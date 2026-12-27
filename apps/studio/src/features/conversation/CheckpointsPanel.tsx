import { useId, useLayoutEffect, useRef, useState, type Ref } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import type { DeliveryChange } from "../changes/use-change-overview";
import { usePanelVisible } from "../docking/panel-visibility";
import {
  checkpointPathCount,
  checkpointPaths,
  matchesCheckpoint,
  useCheckpointCatalog,
} from "../shared/checkpoint-catalog";
import {
  checkpointTitle,
  checkpointStep,
  checkpointNodes,
  checkpointDateFormat,
} from "../../../../../packages/client-core/shared/checkpoint-labels";
import type { CheckpointTarget } from "../shared/use-checkpoint-details";
import { CheckpointPaths, CheckpointVerification } from "./CheckpointEvidence";
import { CheckpointRecoveryPreview } from "./CheckpointRecoveryPreview";
import "./checkpoints.css";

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

function CheckpointRow({
  item,
  sessionId,
  expanded,
  latest,
  onToggle,
  onOpenChange,
  onReplay,
  summaryRef,
  dateFormat,
}: {
  item: RecordValue;
  sessionId: string;
  expanded: boolean;
  latest: boolean;
  onToggle: () => void;
  onOpenChange?: (change: DeliveryChange) => void;
  onReplay?: (runId: string) => void;
  summaryRef?: Ref<HTMLButtonElement>;
  dateFormat: Intl.DateTimeFormat;
}) {
  const t = useTranslation();
  const detailsId = useId();
  const { profileAccess } = useClient();
  const step = checkpointStep(item, t);
  const nodes = checkpointNodes(item);
  const title = checkpointTitle(item, nodes, step, t);
  const at = Date.parse(text(item.saved_at));
  const counts = record(item.outcome_counts);
  const paths = checkpointPaths(item);
  const totalPaths = checkpointPathCount(item);
  const target = {
    sessionId,
    runId: text(item.source_run_id),
    checkpointId: text(record(item.checkpoint_ref).checkpoint_id),
  };
  return (
    <li className="checkpoint-entry" data-expanded={expanded}>
      <button
        type="button"
        ref={summaryRef}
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
                <CheckpointVerification counts={counts} target={target} />
              )}
              {paths.length > 0 && (
                <CheckpointPaths
                  sample={paths}
                  total={totalPaths}
                  target={target}
                  onOpenChange={onOpenChange}
                />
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
              {profileAccess !== "history" &&
                <CheckpointRecoveryPreview checkpoint={item} sessionId={sessionId} onReplay={onReplay} />}
            </div>
          </>
        )}
      </div>
    </li>
  );
}

export function CheckpointsPanel({
  sessionId,
  onOpenChange,
  onReplay,
  reveal,
}: {
  sessionId: string;
  reveal?: CheckpointTarget;
  onReplay?: (runId: string) => void;
  onOpenChange?: (change: DeliveryChange) => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const { connected } = useClient();
  const visible = usePanelVisible();
  const handled = useRef<CheckpointTarget>(undefined);
  const requested =
    reveal?.sessionId === sessionId && handled.current !== reveal
      ? reveal
      : undefined;
  const list = useCheckpointCatalog(sessionId, visible, requested);
  const { more, loadingMore, pageError, loadNext } = list;
  const [selection, setSelection] = useState<string | null | undefined>();
  const summaryRef = useRef<HTMLButtonElement>(null);
  const groups = new Map<string, RecordValue[]>();
  for (const row of list.rows) {
    const source = text(row.source_run_id);
    if (!groups.has(source)) groups.set(source, []);
    groups.get(source)!.push(row);
  }
  const firstId = list.rows[0] ? checkpointId(list.rows[0]) : "";
  const active = selection === undefined ? firstId : selection;
  const dateFormat = checkpointDateFormat(preferences.language);
  const row =
    requested && list.rows.find((item) => matchesCheckpoint(item, requested));
  const targetId = row && checkpointId(row);
  useLayoutEffect(() => {
    if (!visible || !requested || !targetId) return;
    if (active !== targetId) {
      setSelection(targetId);
      return;
    }
    const button = summaryRef.current;
    const view = button?.ownerDocument.defaultView;
    if (!button || !view) return;
    // Dockview attaches the activated panel after React commits its content.
    const frame = view.requestAnimationFrame(() => {
      button.focus({ preventScroll: true });
      button.scrollIntoView?.({ block: "nearest", inline: "nearest" });
      if (button.ownerDocument.activeElement === button)
        handled.current = requested;
    });
    return () => view.cancelAnimationFrame(frame);
  }, [visible, requested, targetId, active]);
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
                void list.retry().catch(() => {});
              }}
            >
              {t("Retry")}
            </button>
          </div>
        ) : null}
        {requested && !row && !more && list.loaded && !list.error && (
          <p className="checkpoint-feedback" role="status">
            {t("This checkpoint is no longer in the timeline.")}
          </p>
        )}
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
                    onOpenChange={onOpenChange}
                    onReplay={(id) => {
                      setSelection(undefined);
                      onReplay?.(id);
                    }}
                    expanded={active === id}
                    latest={id === firstId}
                    dateFormat={dateFormat}
                    summaryRef={targetId === id ? summaryRef : undefined}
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
