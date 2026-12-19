import { useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { record } from "../../../../../packages/client-core/records";
import { modelProfileIssues } from "../../../../../packages/client-core/settings/model-rules";
import { profile, type ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";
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
