import { useId } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, type IconName } from "../../../../../packages/design-system/ui";
import "./compact-activity.css";

export function ActivityLabel({
  label,
  running,
  live,
  describedBy,
}: {
  label: string;
  running?: boolean;
  live?: boolean;
  describedBy?: string;
}) {
  const t = useTranslation();
  return (
    <span
      className={`compact-activity-name${running ? " activity-loading" : ""}`}
      role={live ? "status" : undefined}
      aria-label={live ? t("Run activity") : undefined}
      aria-describedby={describedBy}
      aria-live={live ? "polite" : undefined}
      aria-atomic={live || undefined}
    >
      {label}
    </span>
  );
}

export function ActivityStatus({
  label,
  running,
  icon = "sparkle",
  detail,
}: {
  label: string;
  running: boolean;
  icon?: IconName;
  detail?: string;
}) {
  const detailId = useId();
  return (
    <section className="compact-activity" aria-busy={running}>
      <div className="compact-activity-status">
        <Glyph name={icon} size={14} />
        <ActivityLabel label={label} running={running} live describedBy={detail ? detailId : undefined} />
        {detail && (
          <small id={detailId} data-no-i18n title={detail}>
            {detail}
          </small>
        )}
      </div>
    </section>
  );
}
