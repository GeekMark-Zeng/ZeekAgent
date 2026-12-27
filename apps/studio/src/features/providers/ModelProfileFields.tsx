import { createContext, useContext, useEffect, useRef } from "react";
import { records, type RecordValue } from "../../../../../packages/client-core/records";
import { discoveredProfile } from "../../../../../packages/client-core/providers/discovered-profile";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Button, Field, Toggle } from "../../../../../packages/design-system/ui";
import { profile, type ModelProfile } from "../../../../../packages/client-core/providers/model-profiles";
import { ReasoningFields } from "./ReasoningFields";
import { ProviderSelect } from "./ProviderSelect";

// SchemaFields also ships on the chat startup path. Inject the catalog lookup
// from the provider editors so the initial chat bundle stays small.
type Defaults = (candidate: RecordValue) => RecordValue;
export const ModelProviderContext = createContext<Defaults>(candidate => candidate);

export function ModelProfileFields({
  value,
  resolveDefaults,
  candidates,
  existing,
  discovery,
  onChange: publish,
}: {
  value: unknown;
  resolveDefaults?: Defaults;
  candidates?: RecordValue[];
  existing?: boolean;
  discovery?: boolean;
  onChange: (model: ModelProfile) => void;
}) {
  const model = profile(value);
  const inherited = useContext(ModelProviderContext);
  const lookup = (name: string) =>
    (resolveDefaults ?? inherited)({
      ...candidates?.find((candidate) => candidate.name === name.trim()),
      name,
    });
  const baseline = lookup(model.name);
  const sources = records(baseline.metadata_sources);
  const overrides = useRef(new Set<keyof ModelProfile>());
  const original = useRef(model.name);
  const previousCandidates = useRef(candidates);
  function merge(next: RecordValue) {
    const result = discoveredProfile(next);
    for (const key of overrides.current) Object.assign(result, { [key]: model[key] });
    if (!result.reasoning) {
      result.reasoning_effort_levels = [];
      delete result.reasoning_effort;
    }
    if (!result.vision) result.image_media_types = [];
    return result;
  }
  useEffect(() => {
    if (previousCandidates.current === candidates) return;
    previousCandidates.current = candidates;
    if (existing && model.name === original.current) return;
    if (candidates?.some((item) => item.name === model.name.trim())) publish(merge(baseline));
  }, [candidates]);
  function onChange(next: ModelProfile) {
    if (next.name !== model.name) {
      const updated = lookup(next.name);
      const matched = records(updated.metadata_sources).length > 0;
      publish(matched || sources.length ? merge(updated) : next);
      return;
    }
    for (const key of new Set([...Object.keys(model), ...Object.keys(next)])) {
      const field = key as keyof ModelProfile;
      if (JSON.stringify(model[field]) !== JSON.stringify(next[field])) overrides.current.add(field);
    }
    publish(next);
  }
  const capabilities: [
    keyof Pick<ModelProfile, "vision" | "tool_calling" | "structured_output" | "reasoning">,
    string,
    string,
  ][] = [
    ["vision", "Vision", "Accept image input."],
    ["tool_calling", "Tool calling", "Request calls to the available tools."],
    ["structured_output", "Structured output", "Return schema-constrained responses."],
    ["reasoning", "Reasoning", "Declare reasoning support and configure effort when available."],
  ];

  return (
    <Localized>
      <div className="model-profile-fields">
        <Field label="Model ID" hint="The exact model identifier expected by this provider.">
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
        {!discovery && !!sources.length && (
          <div className="model-metadata-heading">
            <small className="muted">
              {[...new Set(sources.map((s) => s.kind))].map((kind, index) => (
                <span key={String(kind)}>
                  {index > 0 && " · "}
                  {kind === "provider"
                    ? "Provider model API"
                    : kind === "official"
                      ? "Provider documentation"
                      : kind === "sdk"
                        ? "SDK reference"
                        : "Offline reference (models.dev)"}
                </span>
              ))}
            </small>
            <Button
              onClick={() => {
                overrides.current.clear();
                publish(discoveredProfile(baseline));
              }}
            >
              Restore model defaults
            </Button>
          </div>
        )}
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
                    ...(key === "vision" && model.vision ? { image_media_types: [] } : {}),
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
        {model.reasoning && <ReasoningFields model={model} onChange={onChange} />}
        {model.vision && (
          <fieldset className="image-types">
            <legend>Supported image types</legend>
            {["image/png", "image/jpeg", "image/webp", "image/gif"].map((mime) => (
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
            ))}
          </fieldset>
        )}
        {!discovery && model.name.trim() && !sources.length && !existing && (
          <p className="muted small">
            This endpoint has no matching model metadata. Check the model ID or enter the missing limits.
          </p>
        )}
      </div>
    </Localized>
  );
}
