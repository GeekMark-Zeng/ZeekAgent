import { useState } from "react";
import { Localized } from "../../i18n";
import { Button, Glyph } from "../../ui";
import { record } from "../../state/records";
import { modelProfileIssues } from "../../contracts/model-rules";
import { profile, type ModelProfile } from "./model-profiles";
import { ModelProfileFields } from "./ModelProfileFields";

export function ModelEditor({
  initial,
  onSave,
  onCancel,
  error,
  busy = false,
}: {
  initial: unknown;
  onSave: (model: ModelProfile) => void;
  onCancel: () => void;
  error: string;
  busy?: boolean;
}) {
  const [model, setModel] = useState(() => profile(structuredClone(initial)));
  const [issue, setIssue] = useState("");
  return (
    <Localized>
      <section className="model-editor" aria-label="Model configuration">
        <div className="model-editor-heading">
          <Glyph name="cpu" />
          <h3>
            {record(initial).name
              ? `Configure ${record(initial).name}`
              : "Add a model"}
          </h3>
        </div>
        <fieldset className="model-editor-fields" disabled={busy}>
          <ModelProfileFields
            value={model}
            legacyConverted={
              record(initial).context_window_tokens === undefined &&
              typeof record(initial).max_input_tokens === "number"
            }
            onChange={(value) => {
              setModel(value);
              setIssue("");
            }}
          />
        </fieldset>
        {(issue || error) && (
          <p className="error-text" role="alert">
            {issue || error}
          </p>
        )}
        <div className="actions">
          <Button
            primary
            disabled={busy}
            onClick={() => {
              const issues = modelProfileIssues(model);
              if (issues.length) setIssue(issues[0]);
              else onSave(model);
            }}
          >
            Save model
          </Button>
          <Button disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </section>
    </Localized>
  );
}
