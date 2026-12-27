import { useState } from "react";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { record, type RecordValue } from "../../../../../packages/client-core/records";
import { modelDraftIssue, profile, type ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";
import { ModelProfileFields } from "./ModelProfileFields";
import { modelDefaults } from "../../../../../packages/client-core/providers/model-defaults";

export function ModelEditor({
  initial,
  definition,
  candidates,
  onSave,
  onCancel,
  error,
  busy = false,
}: {
  initial: unknown;
  definition?: RecordValue;
  candidates?: RecordValue[];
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
            resolveDefaults={candidate => modelDefaults(definition ?? {}, candidate)}
            candidates={candidates}
            existing={!!record(initial).name}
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
              const problem = modelDraftIssue(model);
              if (problem) setIssue(problem);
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
