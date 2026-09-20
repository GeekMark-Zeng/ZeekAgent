import { useEffect, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { Button, Field } from "../../ui";
import { text, type RecordValue } from "../../state/records";
import { effortPattern } from "../../contracts/model-rules";

export function SessionReasoningControl({
  profile,
  effort,
  disabled,
  onChange,
}: {
  profile?: RecordValue;
  effort: string;
  disabled: boolean;
  onChange: (effort: string | null) => void;
}) {
  const t = useTranslation();
  const [draft, setDraft] = useState(effort);
  useEffect(() => setDraft(effort), [effort, profile?.name]);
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
            (level): level is string => typeof level === "string",
          ),
        ),
      ]
    : [];
  const defaultLabel = `${t("Model default")}${profile.reasoning_effort ? ` · ${text(profile.reasoning_effort)}` : ""}`;
  return (
    <Localized>
      <div className="session-reasoning-control">
        {levels.length ? (
          <Field label="Reasoning effort">
            <select
              value={effort}
              disabled={disabled}
              onChange={(event) => onChange(event.target.value || null)}
            >
              <option value="" data-no-i18n>
                {defaultLabel}
              </option>
              {effort && !levels.includes(effort) && (
                <option value={effort} disabled data-no-i18n>
                  {effort}
                </option>
              )}
              {levels.map((level) => (
                <option key={level} value={level} data-no-i18n>
                  {level}
                </option>
              ))}
            </select>
          </Field>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              if (
                !disabled &&
                (!draft || new RegExp(effortPattern).test(draft))
              )
                onChange(draft || null);
            }}
          >
            <Field label="Reasoning effort">
              <input
                value={draft}
                disabled={disabled}
                pattern={effortPattern}
                maxLength={32}
                placeholder={defaultLabel}
                spellCheck={false}
                onChange={(event) => setDraft(event.target.value)}
              />
            </Field>
            <Button
              type="submit"
              icon="check"
              disabled={
                disabled ||
                draft === effort ||
                (!!draft && !new RegExp(effortPattern).test(draft))
              }
            >
              Apply reasoning effort
            </Button>
            <p className="muted small">
              Supported levels are not declared. Enter a level accepted by this
              model, or leave blank for its default.
            </p>
          </form>
        )}
        <p className="muted small">
          For this conversation. Applies to new turns.
        </p>
      </div>
    </Localized>
  );
}
