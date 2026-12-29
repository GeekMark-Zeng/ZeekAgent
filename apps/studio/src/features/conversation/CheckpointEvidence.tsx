import { useContext, useId, useState } from "react";
import { LanguageContext, useTranslation } from "../../../../../packages/design-system/i18n";
import builtInChecks from "../../../../../packages/design-system/locales/verification.zh.json";
import { useClient } from "../../state/client-context";
import type { RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import type { DeliveryChange } from "../changes/use-change-overview";
import {
  useCheckpointDetails,
  type CheckpointTarget,
} from "../shared/use-checkpoint-details";

const verdicts = [
  {
    kind: "passed",
    icon: "check",
    label: "{count} passed",
    explanation: "Verification evidence",
  },
  {
    kind: "blocked",
    icon: "pause",
    label: "{count} blocked",
    explanation: "Reason blocked",
  },
  {
    kind: "failed",
    icon: "close",
    label: "{count} failed",
    explanation: "Reason failed",
  },
] as const;
type Verdict = (typeof verdicts)[number]["kind"];

// Only exact built-in checks are presentation copy. Keep all other
// requirements and every recorded observation in the author's words.
function RecordedRequirement({ value }: { value: string | null | undefined }) {
  const t = useTranslation();
  const language = useContext(LanguageContext);
  if (language === "zh-CN" && value && Object.hasOwn(builtInChecks, value)) {
    return <strong data-no-i18n title={value}>{builtInChecks[value as keyof typeof builtInChecks]}</strong>;
  }
  return <strong data-no-i18n>{value || t("No requirement text was recorded.")}</strong>;
}

function DetailFeedback({
  error,
  retry,
}: {
  error?: string;
  retry: () => void;
}) {
  const t = useTranslation();
  const { connected } = useClient();
  return error ? (
    <div className="checkpoint-detail-feedback" role="alert">
      <span>{t(error)}</span>
      <button type="button" disabled={!connected} onClick={retry}>
        {t("Retry")}
      </button>
    </div>
  ) : (
    <p className="checkpoint-detail-feedback" role="status">
      {t(
        connected
          ? "Loading checkpoint details…"
          : "Waiting for service connection.",
      )}
    </p>
  );
}

export function CheckpointVerification({
  counts,
  target,
}: {
  counts: RecordValue;
  target: CheckpointTarget;
}) {
  const t = useTranslation();
  const region = useId();
  const [selected, setSelected] = useState<Verdict>();
  const details = useCheckpointDetails(target, selected);
  const kind = verdicts.find((v) => v.kind === selected);
  return (
    <div className="checkpoint-verdicts">
      <h4>{t("Recorded verification")}</h4>
      <ul className="checkpoint-verdict-toggles">
        {verdicts.map(
          ({ kind, icon, label }) =>
            typeof counts[kind] === "number" && (
              <li key={kind}>
                <button
                  type="button"
                  className={`checkpoint-verdict ${kind}`}
                  aria-expanded={selected === kind}
                  aria-controls={region}
                  onClick={() =>
                    setSelected(selected === kind ? undefined : kind)
                  }
                >
                  <Glyph name={icon} size={14} />
                  {t(label).replace("{count}", String(counts[kind]))}
                  <Glyph
                    name="chevron"
                    size={11}
                    className="checkpoint-disclosure"
                  />
                </button>
              </li>
            ),
        )}
      </ul>
      <div id={region} hidden={!kind}>
        {kind &&
          (details.data ? (
            details.data.items.length ? (
              <ol className="checkpoint-criteria">
                {details.data.items.map((item, index) => (
                  <li key={index}>
                    <RecordedRequirement value={item.requirement} />
                    {selected !== "passed" && !!item.reasons?.length && (
                      <div className={`criterion-evidence criterion-reasons ${selected}`}>
                        <span>{t(kind.explanation)}</span>
                        {item.reasons.map(reason => <p key={reason}>{t(reason)}</p>)}
                      </div>
                    )}
                    {(item.evidence || !item.reasons?.length) && (
                      <div className="criterion-evidence">
                        <span>{t(selected === "passed" ? kind.explanation : "Recorded observation")}</span>
                        <p data-no-i18n>
                          {item.evidence || t("No explanation was recorded for this item.")}
                        </p>
                      </div>
                    )}
                  </li>
                ))}
              </ol>
            ) : (
              <p>{t("No matching items were recorded.")}</p>
            )
          ) : (
            <DetailFeedback {...details} />
          ))}
      </div>
    </div>
  );
}

export function CheckpointPaths({
  sample,
  total,
  target,
  onOpenChange,
}: {
  sample: string[];
  total: number;
  target: CheckpointTarget;
  onOpenChange?: (change: DeliveryChange) => void;
}) {
  const t = useTranslation();
  const region = useId();
  const [expanded, setExpanded] = useState(false);
  const details = useCheckpointDetails(target, expanded ? "paths" : undefined);
  const paths = expanded && details.data ? details.data.paths : sample;
  const more = total - sample.length;
  return (
    <div className="checkpoint-paths">
      <h4>{t("Recorded changes")}</h4>
      <ul id={region}>
        {paths.map((path) => (
          <li key={path}>
            <button
              className="checkpoint-file-link"
              type="button"
              disabled={!onOpenChange}
              onClick={() =>
                onOpenChange?.({
                  ...target,
                  pathCount: total,
                  path,
                  files: paths.map((path) => ({ path })),
                })
              }
            >
              <Glyph name="file" size={13} />
              <code data-no-i18n>{path}</code>
            </button>
          </li>
        ))}
      </ul>
      {more > 0 && (
        <button
          type="button"
          className="checkpoint-paths-toggle"
          aria-expanded={expanded}
          aria-controls={region}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded
            ? t("Show fewer files")
            : t("And {count} more paths").replace("{count}", String(more))}
          <Glyph name="chevron" size={11} className="checkpoint-disclosure" />
        </button>
      )}
      {expanded && !details.data && <DetailFeedback {...details} />}
    </div>
  );
}
