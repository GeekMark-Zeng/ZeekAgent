import { useRef, useState, type ReactNode } from "react";
import { checkpointStep } from "../../../../../packages/client-core/shared/checkpoint-labels";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  stableKey,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { previewAction, previewBlocked } from "../shared/result-actions";
import { toolPresentation } from "./tool-presentation";

export function CheckpointRecoveryPreview({
  checkpoint,
  sessionId,
  onReplay,
}: {
  checkpoint: RecordValue;
  sessionId: string;
  onReplay?: (runId: string) => void;
}) {
  const { api, connected, openAction } = useClient();
  const t = useTranslation();
  const [preview, setPreview] = useState<{
    result: RecordValue;
    generation: number;
  }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const runId = text(checkpoint.source_run_id);
  const ref = checkpoint.checkpoint_ref;
  const path = { run_id: runId };
  const available = !!(
    checkpoint.recoverable &&
    runId &&
    text(record(ref).checkpoint_id)
  );
  const load = async () => {
    if (!available || !connected || pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setPreview(undefined);
    try {
      const source = record(await api.read("getRun", { path }, true));
      if (
        source.id !== runId ||
        typeof source.generation !== "number" ||
        typeof source.version !== "number"
      )
        throw new Error(t("Run state changed. Review its latest status."));
      const result = record(
        (
          await request("previewResume", {
            path,
            headers: versionHeaders(source),
            body: {
              expected_generation: source.generation,
              checkpoint_ref: ref,
            },
          })
        ).data,
      );
      if (
        result.source_run_id !== runId ||
        result.source_version !== source.version ||
        result.checkpoint_generation !== checkpoint.generation ||
        result.session_id !== sessionId ||
        stableKey(result.checkpoint_ref) !== stableKey(ref) ||
        !result.preview_id ||
        !result.impact_digest
      )
        throw new Error(
          t("The recovery preview no longer matches this checkpoint."),
        );
      setPreview({ result, generation: source.generation });
    } catch (failure) {
      setError(t(failure instanceof Error ? failure.message : String(failure)));
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };
  const confirm = () => {
    if (!preview || !available || !connected) return;
    const reason = previewBlocked(preview.result);
    if (reason) {
      setError(t(reason));
      setPreview(undefined);
      return;
    }
    const action = previewAction("previewResume", preview.result, path, {
      expected_generation: preview.generation,
    });
    if (!action || typeof action.presentation !== "object") return;
    openAction({
      ...action,
      presentation: { ...action.presentation, checkpoint },
      onSuccess(accepted) {
        // A short replay may already be idle when the session refresh returns.
        // Subscribe to the acknowledged run even if no active run was observed.
        setPreview(undefined);
        const id = text(accepted.run_id);
        if (id && id !== runId) onReplay?.(id);
      },
    });
  };
  if (!available)
    return (
      <p className="checkpoint-unavailable">
        {t(text(checkpoint.reason) || "Recovery unavailable")}
      </p>
    );
  const result = preview?.result;
  return (
    <div className="checkpoint-recovery">
      {!preview && (
        <button
          type="button"
          className="checkpoint-preview-link"
          disabled={!connected || busy}
          onClick={() => void load()}
        >
          {t(busy ? "Preparing recovery preview…" : "Preview recovery")}
          <Glyph name="right" size={12} />
        </button>
      )}
      {error && (
        <p role="alert" className="error-text">
          {error}
        </p>
      )}
      {result && (
        <CheckpointImpact result={result}>
          <Button
            icon="history"
            iconOnly={false}
            disabled={!connected}
            onClick={confirm}
          >
            Review replay
          </Button>
        </CheckpointImpact>
      )}
    </div>
  );
}

export function CheckpointImpact({
  result,
  checkpoint,
  children,
}: {
  result: RecordValue;
  checkpoint?: RecordValue;
  children?: ReactNode;
}) {
  const t = useTranslation();
  const step = checkpoint && checkpointStep(checkpoint, t);
  const turn = typeof checkpoint?.turn_number === "number"
    ? t("Task {number}").replace("{number}", String(checkpoint.turn_number)) : "";
  const task = text(checkpoint?.task_excerpt);
  const paths = Array.isArray(result.changed_paths)
    ? result.changed_paths.filter((p): p is string => typeof p === "string")
    : [];
  const effects = records(result.side_effects);
  return (
    <div
      className="checkpoint-impact"
      role="region"
      aria-label={t("Recovery preview")}
    >
      <h4>{[turn, step].filter(Boolean).join(" · ") || t("Recovery preview")}</h4>
      {task && <p className="checkpoint-replay-task" data-no-i18n>{task}</p>}
      {result.comparison_kind !== "no_workspace" && (
        <p>{t("Replay uses the current workspace files.")}</p>
      )}
      {paths.length > 0 && (
        <details>
          <summary>
            {t("{count} paths differ from the baseline").replace(
              "{count}",
              String(paths.length),
            )}
          </summary>
          <ul>
            {paths.map((p) => (
              <li key={p}>
                <code>{p}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      {effects.length > 0 && (
        <details>
          <summary>
            {t("{count} recorded operations").replace(
              "{count}",
              String(effects.length),
            )}
          </summary>
          <ul>
            {effects.map((op) => (
              <li key={text(op.id)}>
                {text(record(op.normalized_action).tool)
                  ? t(toolPresentation(text(record(op.normalized_action).tool))[0])
                  : text(op.id)} ·{" "}
                {t(text(op.status))}
              </li>
            ))}
          </ul>
        </details>
      )}
      {Array.isArray(result.warnings) && (
        <ul className="checkpoint-warnings">
          {result.warnings
            .filter((v): v is string => typeof v === "string")
            .map((w) => (
              <li key={w}>{t(w)}</li>
            ))}
        </ul>
      )}
      {children}
    </div>
  );
}
