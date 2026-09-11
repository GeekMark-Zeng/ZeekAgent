import { Localized } from "../../i18n";
import { useState } from "react";
import type { ModelProfile } from "./model-profiles";
import { Button, Field, Glyph, Toggle } from "../../ui";
export function ModelEditor({
  initial,
  onSave,
  onCancel,
  error,
  busy = false,
}: {
  initial: ModelProfile;
  onSave: (model: ModelProfile) => void;
  onCancel: () => void;
  error: string;
  busy?: boolean;
}) {
  const [model, setModel] = useState(() => structuredClone(initial));
  const capabilities: [
    keyof Pick<
      ModelProfile,
      "vision" | "tool_calling" | "structured_output" | "reasoning"
    >,
    string,
    string,
  ][] = [
    ["vision", "Vision", "Accept image input."],
    ["tool_calling", "Tool calling", "Request calls to the available tools."],
    [
      "structured_output",
      "Structured output",
      "Return schema-constrained responses.",
    ],
    [
      "reasoning",
      "Published reasoning",
      "Expose reasoning only when the provider supplies it.",
    ],
  ];
  return (
    <Localized>
      <section className="model-editor" aria-label="Model configuration">
        <div className="model-editor-heading">
          <Glyph name="cpu" />
          <h3>{initial.name ? `Configure ${initial.name}` : "Add a model"}</h3>
        </div>
        <Field
          label="Model ID"
          hint="The exact model identifier expected by this provider."
        >
          <input
            value={model.name}
            placeholder="e.g. custom-model-v2"
            onChange={(e) =>
              setModel({
                ...model,
                name: e.target.value,
              })
            }
          />
        </Field>
        <div className="form-grid">
          <Field label="Input token limit">
            <input
              type="number"
              min={1}
              step={1}
              value={model.max_input_tokens || ""}
              onChange={(e) =>
                setModel({
                  ...model,
                  max_input_tokens: Number(e.target.value),
                })
              }
            />
          </Field>
          <Field label="Output token limit">
            <input
              type="number"
              min={1}
              step={1}
              value={model.max_output_tokens || ""}
              onChange={(e) =>
                setModel({
                  ...model,
                  max_output_tokens: Number(e.target.value),
                })
              }
            />
          </Field>
        </div>
        <div className="capability-grid">
          {capabilities.map(([key, label, description]) => (
            <div className="setting-row" key={key}>
              <div>
                <strong>{label}</strong>
                <p>{description}</p>
              </div>
              <Toggle
                label={label}
                checked={model[key]}
                onChange={() =>
                  setModel({
                    ...model,
                    [key]: !model[key],
                  })
                }
              />
            </div>
          ))}
        </div>
        {model.vision && (
          <fieldset className="image-types">
            <legend>Supported image types</legend>
            {["image/png", "image/jpeg", "image/webp", "image/gif"].map(
              (mime) => (
                <label className="check-label" key={mime}>
                  <input
                    type="checkbox"
                    checked={model.image_media_types.includes(mime)}
                    onChange={(e) =>
                      setModel({
                        ...model,
                        image_media_types: e.target.checked
                          ? [...model.image_media_types, mime]
                          : model.image_media_types.filter((v) => v !== mime),
                      })
                    }
                  />
                  {mime}
                </label>
              ),
            )}
          </fieldset>
        )}
        <p className="muted small">
          These are declarations for this model only. A discovered name does not
          prove its capabilities.
        </p>
        {error && (
          <p className="error-text" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <Button primary disabled={busy} onClick={() => onSave(model)}>
            Save model
          </Button>
          <Button onClick={onCancel}>Cancel</Button>
        </div>
      </section>
    </Localized>
  );
}
