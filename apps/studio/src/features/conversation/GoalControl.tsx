import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";

export function GoalControl({
  enabled,
  pending,
  disabled,
  hint,
  onClose,
}: {
  enabled: boolean;
  pending: boolean;
  disabled: boolean;
  hint: string;
  onClose: () => void;
}) {
  const t = useTranslation();
  if (!enabled) return null;
  return (
    <button
      type="button"
      className="goal-control"
      aria-label={t("Turn off Goal")}
      aria-busy={pending}
      data-tooltip={pending ? t("Updating Goal…") : hint}
      disabled={disabled || pending}
      onClick={onClose}
    >
      <span className="goal-control-icon" aria-hidden="true">
        <Glyph name="goal" size={14} className="goal-control-target" />
        <Glyph name="close" size={12} className="goal-control-close" />
      </span>
      <span>Goal</span>
    </button>
  );
}
