import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Button } from "../../../../../packages/design-system/ui";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { effortPattern } from "../../../../../packages/client-core/settings/model-rules";
import { ReasoningSlider } from "./ReasoningSlider";

export function SessionReasoningControl({
  profile,
  effort,
  disabled,
  onChange,
  protocol,
}: {
  profile?: RecordValue;
  effort: string;
  disabled: boolean;
  onChange: (effort: string | null) => void;
  protocol?: string;
}) {
  const t = useTranslation();
  if (!profile || profile.reasoning !== true)
    return (
      <Localized>
        <div className="session-reasoning-control">
          <p className="muted small">
            {profile
              ? t("Reasoning is not enabled for this model.")
              : t("Choose a model to configure reasoning effort.")}
          </p>
          {!!effort && (
            <Button
              icon="refresh"
              disabled={disabled}
              onClick={() => onChange(null)}
            >
              Use model default
            </Button>
          )}
        </div>
      </Localized>
    );
  const levels = Array.isArray(profile.reasoning_effort_levels)
    ? [
        ...new Set(
          profile.reasoning_effort_levels.filter(
            (level): level is string =>
              typeof level === "string" &&
              new RegExp(effortPattern).test(level),
          ),
        ),
      ]
    : [];
  return (
    <ReasoningSlider
      key={text(profile.name)}
      effort={effort}
      disabled={disabled}
      onChange={onChange}
      levels={
        levels.length
          ? levels
          : protocol === "cohere_chat"
            ? ["none", "enabled"]
            : ["low", "medium", "high"]
      }
      commonLevels={!levels.length && protocol !== "cohere_chat"}
      defaultEffort={text(profile.reasoning_effort)}
    />
  );
}
