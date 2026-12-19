import { Localized } from "../../../../../packages/design-system/i18n";
import { Field, Toggle } from "../../../../../packages/design-system/ui";
import { profile, type ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";
import { ReasoningFields } from "./ReasoningFields";
import { ProviderSelect } from "./ProviderSelect";

export function ModelProfileFields({
  value,
  onChange,
}: {
  value: unknown;
  onChange: (model: ModelProfile) => void;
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
          <Field label="Model output ceiling">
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
        <Field
          label="Context capacity type"
          hint="Use shared capacity unless the provider explicitly declares a separate input window."
        >
          <ProviderSelect
            label="Context capacity type"
            icon="database"
            value={model.context_window_kind || "shared"}
            onChange={(value) =>
              onChange({
                ...model,
                context_window_kind: value === "input" ? "input" : "shared",
              })
            }
            options={[
              { value: "shared", label: "Shared input and output" },
              { value: "input", label: "Independent input window" },
            ]}
          />
        </Field>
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
