import { useEffect, useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { ProviderSelect } from "./ProviderSelect";
import { effortPattern } from "../../../../../packages/client-core/settings/model-rules";
import type { ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";

export function ReasoningFields({
  model,
  onChange,
}: {
  model: ModelProfile;
  onChange: (model: ModelProfile) => void;
}) {
  const levels = model.reasoning_effort_levels;
  const serialized = JSON.stringify(levels);
  const [draft, setDraft] = useState(() => levels.join(", "));
  useEffect(() => {
    if (JSON.stringify(draft.split(/[,\s]+/).filter(Boolean)) !== serialized)
      setDraft(levels.join(", "));
  }, [serialized]);
  const setEffort = (value: string) => {
    const next = { ...model };
    if (value) next.reasoning_effort = value;
    else delete next.reasoning_effort;
    onChange(next);
  };
  return (
    <Localized>
      <div className="reasoning-fields">
        <Field label="Supported effort levels">
          <input
            value={draft}
            placeholder="e.g. low, medium, high"
            spellCheck={false}
            onChange={(event) => {
              setDraft(event.target.value);
              onChange({
                ...model,
                reasoning_effort_levels: event.target.value
                  .split(/[,\s]+/)
                  .filter(Boolean),
              });
            }}
          />
        </Field>
        <Field label="Reasoning effort">
          {levels.length ? (
            <ProviderSelect
              label="Reasoning effort"
              icon="brain"
              value={model.reasoning_effort ?? ""}
              options={[
                { value: "", label: "Provider default" },
                ...[...new Set(levels)].map((level) => ({
                  value: level,
                  label: level,
                  literal: true,
                })),
              ]}
              onChange={setEffort}
            />
          ) : (
            <input
              value={model.reasoning_effort ?? ""}
              pattern={effortPattern}
              placeholder="Provider default"
              spellCheck={false}
              onChange={(event) => setEffort(event.target.value)}
            />
          )}
        </Field>
        <p className="muted small">
          Declare only levels supported by this model. An empty list means
          unknown support; leave effort blank to use the provider default.
        </p>
        <p className="muted small">
          Saved per model and applied to new runs. Active runs retain their
          accepted configuration.
        </p>
      </div>
    </Localized>
  );
}
