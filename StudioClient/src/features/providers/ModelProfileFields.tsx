import { Localized } from "../../i18n";
import { Field, Toggle } from "../../ui";
import { profile, type ModelProfile } from "./model-profiles";
import { record } from "../../state/records";
import { ReasoningFields } from "./ReasoningFields";

export function ModelProfileFields({
  value,
  onChange,
  legacyConverted = false,
}: {
  value: unknown;
  onChange: (model: ModelProfile) => void;
  legacyConverted?: boolean;
}) {
  const model = profile(value);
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
      "Reasoning",
      "Declare reasoning support and configure effort when available.",
    ],
  ];

  return (
    <Localized>
      <div className="model-profile-fields">
        {(legacyConverted ||
          (record(value).context_window_tokens === undefined &&
            typeof record(value).max_input_tokens === "number")) && (
          <p className="inline-result">
            Converted from the previous input and output limits. Review the
            shared context window before saving.
          </p>
        )}
        <Field
          label="Model ID"
          hint="The exact model identifier expected by this provider."
        >
          <input
            value={model.name}
            placeholder="e.g. custom-model-v2"
            onChange={(e) =>
              onChange({
                ...model,
                name: e.target.value,
              })
            }
          />
        </Field>
        <div className="form-grid">
          <Field label="Context window tokens">
            <input
              type="number"
              min={1}
              step={1}
              value={model.context_window_tokens || ""}
              onChange={(e) =>
                onChange({
                  ...model,
                  context_window_tokens: Number(e.target.value),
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
                onChange({
                  ...model,
                  max_output_tokens: Number(e.target.value),
                })
              }
            />
          </Field>
        </div>
        <p className="muted small">
          The context window includes input and output. CoreService reserves the
          output limit before checking input.
        </p>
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
                  onChange({
                    ...model,
                    [key]: !model[key],
                    ...(key === "reasoning" && model.reasoning
                      ? {
                          reasoning_effort: undefined,
                          reasoning_effort_levels: [],
                        }
                      : {}),
                  })
                }
              />
            </div>
          ))}
        </div>
        {model.reasoning && (
          <ReasoningFields model={model} onChange={onChange} />
        )}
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
                      onChange({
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
      </div>
    </Localized>
  );
}
