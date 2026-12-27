import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useState } from "react";
import { Button } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { ModelProfileFields } from "./ModelProfileFields";
import { modelDefaults } from "../../../../../packages/client-core/providers/model-defaults";
import { modelDraftIssue, type ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";
import { record, type RecordValue } from "../../../../../packages/client-core/records";
import { ModelMetadataReference } from "./ModelMetadataReference";
import { discoveredProfile } from "../../../../../packages/client-core/providers/discovered-profile";

export function DiscoveredModelEditor({
  models,
  definition,
  baselines,
  onChange,
  onSave,
  onBack,
  busy,
  error,
}: {
  models: ModelProfile[];
  definition: RecordValue;
  baselines: RecordValue[];
  onChange: (models: ModelProfile[]) => void;
  onSave: () => void;
  onBack: () => void;
  busy: boolean;
  error: string;
}) {
  const [active, setActive] = useState(0);
  const [issue, setIssue] = useState("");
  const t = useTranslation();
  const save = () => {
    const invalid = models.findIndex(model => !!modelDraftIssue(model));
    if (invalid >= 0) {
      setActive(invalid);
      setIssue(modelDraftIssue(models[invalid]));
      return;
    }
    onSave();
  };
  return (
    <Localized>
      <div className="modal-body model-discovery-configuration">
        <p className="muted small">
          Available limits and capabilities are filled automatically. Review them before saving.
        </p>
        <div className="model-discovery-editor">
          <nav aria-label="Selected models" ref={bindTabIndicator}>
            {models.map((model, index) => (
              <button
                type="button"
                key={index}
                className={active === index ? "selected" : ""}
                disabled={busy}
                aria-pressed={active === index}
                aria-label={t("Configure {name}").replace("{name}", model.name)}
                onClick={() => {
                  setActive(index);
                  setIssue("");
                }}
              >
                <span data-no-i18n>{model.name}</span>
              </button>
            ))}
          </nav>
          <fieldset disabled={busy}>
            <ModelMetadataReference
              baseline={record(baselines[active])}
              disabled={busy}
              onReset={() => {
                onChange(
                  models.map((model, index) =>
                    index === active
                      ? discoveredProfile(record(baselines[index]))
                      : model,
                  ),
                );
                setIssue("");
              }}
            />
            <ModelProfileFields
              key={active}
              resolveDefaults={candidate => modelDefaults(definition, candidate)}
              discovery
              value={models[active]}
              onChange={(value) => {
                onChange(
                  models.map((model, index) =>
                    index === active ? value : model,
                  ),
                );
                setIssue("");
              }}
            />
          </fieldset>
        </div>
        {(issue || error) && (
          <p className="error-panel" role="alert">
            {issue || error}
          </p>
        )}
      </div>
      <footer>
        <Button disabled={busy} onClick={onBack}>
          Back to model selection
        </Button>
        <Button primary disabled={busy} onClick={save}>
          Save selected models
        </Button>
      </footer>
    </Localized>
  );
}
