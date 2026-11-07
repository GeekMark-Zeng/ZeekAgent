import { useState } from "react";
import { modelProfileIssues } from "../../contracts/model-rules";
import { Button } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { ModelProfileFields } from "./ModelProfileFields";
import type { ModelProfile } from "./model-profiles";

export function DiscoveredModelEditor({
  models,
  onChange,
  onSave,
  onBack,
  busy,
  error,
}: {
  models: ModelProfile[];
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
    const invalid = models.findIndex(
      (model) => !model.name.trim() || modelProfileIssues(model).length > 0,
    );
    if (invalid >= 0) {
      setActive(invalid);
      setIssue(
        !models[invalid].name.trim()
          ? "A model ID is required."
          : modelProfileIssues(models[invalid])[0],
      );
      return;
    }
    onSave();
  };
  return (
    <Localized>
      <div className="modal-body model-discovery-configuration">
        <p className="muted small">
          Review each selected model. Unknown limits must be filled before
          saving.
        </p>
        <div className="model-discovery-editor">
          <nav aria-label="Selected models">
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
            <ModelProfileFields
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
