import { useEffect, useId, useRef, useState, type CSSProperties } from "react";
import { useTranslation } from "../../i18n";

const names: Record<string, string> = {
  none: "None",
  minimal: "Minimal",
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra high",
  max: "Maximum",
  enabled: "Enabled",
};
const orderedLevels = Object.keys(names);
const adjustmentKeys = new Set([
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "ArrowDown",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

export function ReasoningSlider({
  effort,
  levels,
  defaultEffort,
  commonLevels,
  disabled,
  onChange,
}: {
  effort: string;
  levels: string[];
  defaultEffort: string;
  commonLevels: boolean;
  disabled: boolean;
  onChange: (value: string | null) => void;
}) {
  const t = useTranslation();
  const id = useId();
  const [draft, setDraft] = useState(effort);
  const submitted = useRef<string | undefined>(undefined);
  const cancelled = useRef(false);
  const available = [...new Set(levels)];
  if (commonLevels && defaultEffort && !available.includes(defaultEffort))
    available.push(defaultEffort);
  if (effort && !available.includes(effort)) available.push(effort);
  if (available.every((level) => orderedLevels.includes(level)))
    available.sort(
      (left, right) =>
        orderedLevels.indexOf(left) - orderedLevels.indexOf(right),
    );
  const stops = ["", ...available];
  const choices = JSON.stringify(stops);
  useEffect(() => {
    if (!disabled) {
      setDraft(effort);
      submitted.current = undefined;
      cancelled.current = false;
    }
  }, [effort, disabled, choices]);
  const label = (value: string) =>
    !value
      ? t("Default")
      : Object.hasOwn(names, value)
        ? t(names[value])
        : value;
  const current = Math.max(0, stops.indexOf(draft));
  const description = draft
    ? label(draft)
    : `${t("Model default")}${defaultEffort ? ` · ${label(defaultEffort)}` : ""}`;
  const commit = (position: string) => {
    const index = Number(position);
    if (
      disabled ||
      cancelled.current ||
      !Number.isInteger(index) ||
      index < 0 ||
      index >= stops.length
    )
      return;
    const value = stops[index];
    if (value === effort || value === submitted.current) return;
    submitted.current = value;
    onChange(value || null);
  };
  const cancel = () => {
    cancelled.current = true;
    setDraft(effort);
  };
  return (
    <div
      className="session-reasoning-control reasoning-slider"
      data-disabled={disabled}
    >
      <div className="reasoning-slider-heading">
        <label
          htmlFor={id}
          data-tooltip={
            commonLevels
              ? t("Common effort levels; support depends on the model.")
              : undefined
          }
        >
          {t("Reasoning effort")}
        </label>
        <output htmlFor={id} data-no-i18n data-tooltip={description}>
          {label(draft)}
        </output>
      </div>
      <input
        id={id}
        type="range"
        min={0}
        max={stops.length - 1}
        step={1}
        value={current}
        aria-label={t("Reasoning effort")}
        aria-valuetext={description}
        aria-describedby={`${id}-hint`}
        disabled={disabled}
        style={
          {
            "--reasoning-position": `${(current / (stops.length - 1)) * 100}%`,
          } as CSSProperties
        }
        onChange={(event) => {
          cancelled.current = false;
          setDraft(stops[Number(event.target.value)]);
        }}
        onPointerUp={(event) => commit(event.currentTarget.value)}
        onPointerCancel={cancel}
        onKeyDown={(event) => {
          if (event.key === "Escape") cancel();
        }}
        onKeyUp={(event) => {
          if (adjustmentKeys.has(event.key)) commit(event.currentTarget.value);
        }}
        onBlur={(event) => commit(event.currentTarget.value)}
      />
      <div className="reasoning-slider-scale" aria-hidden="true">
        {stops.map(
          (value, index) =>
            (stops.length <= 5 ||
              index === 0 ||
              index === stops.length - 1) && (
              <span
                key={value}
                data-no-i18n
                style={{ left: `${(index / (stops.length - 1)) * 100}%` }}
                className={
                  index === 0
                    ? "first"
                    : index === stops.length - 1
                      ? "last"
                      : ""
                }
              >
                {label(value)}
              </span>
            ),
        )}
      </div>
      <p id={`${id}-hint`} className="reasoning-slider-hint">
        {t("Applies to new turns")}
        {commonLevels && (
          <span className="sr-only">
            . {t("Common effort levels; support depends on the model.")}
          </span>
        )}
      </p>
    </div>
  );
}
