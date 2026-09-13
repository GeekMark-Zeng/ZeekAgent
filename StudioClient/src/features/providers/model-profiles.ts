import type { ModelProfile as ContractModel } from "../../contracts/models/ModelProfile";
import { record, records, text, type RecordValue } from "../../state/records";
import { modelProfileIssues } from "../../contracts/model-rules";
export type ModelProfile = Omit<
  ContractModel,
  "max_input_tokens" | "context_window_tokens"
> & {
  context_window_tokens: number;
  reasoning: boolean;
  reasoning_effort_levels: string[];
  image_media_types: string[];
};
export const emptyModel = (): ModelProfile => ({
  name: "",
  context_window_tokens: 0,
  max_output_tokens: 0,
  vision: false,
  tool_calling: false,
  structured_output: false,
  reasoning: false,
  reasoning_effort_levels: [],
  image_media_types: [],
  capability_source: "declared",
});
export function profile(value: unknown): ModelProfile {
  const { max_input_tokens: legacyInput, ...model } = record(value);
  const legacyWindow =
    typeof legacyInput === "number" &&
    typeof model.max_output_tokens === "number"
      ? legacyInput + model.max_output_tokens
      : 0;
  return {
    ...emptyModel(),
    ...model,
    context_window_tokens: model.context_window_tokens ?? legacyWindow,
    reasoning_effort_levels: Array.isArray(model.reasoning_effort_levels)
      ? model.reasoning_effort_levels.filter(
          (level): level is string => typeof level === "string",
        )
      : [],
    image_media_types: Array.isArray(model.image_media_types)
      ? model.image_media_types.filter(
          (mime): mime is string => typeof mime === "string",
        )
      : [],
  } as ModelProfile;
}
export function replaceProfile(
  definition: RecordValue,
  next: ModelProfile,
  originalName?: string,
) {
  const models = records(definition.model_profiles);
  if (!next.name.trim()) throw new Error("A model ID is required.");
  const issues = modelProfileIssues(next);
  if (issues.length) throw new Error(issues[0]);
  if (
    models.some(
      (model) => model.name === next.name.trim() && model.name !== originalName,
    )
  )
    throw new Error("This provider already contains that model ID.");
  const saved = {
    ...next,
    name: next.name.trim(),
    capability_source: "declared",
  };
  if (saved.reasoning_effort == null) delete saved.reasoning_effort;
  if (!saved.reasoning_effort_levels.length)
    delete (saved as Partial<ModelProfile>).reasoning_effort_levels;
  return {
    ...definition,
    model_profiles: originalName
      ? models.map((model) => (model.name === originalName ? saved : model))
      : [...models, saved],
  };
}
export function configuredModels(providers: RecordValue[]) {
  return providers
    .filter((provider) => provider.enabled !== false)
    .flatMap((provider) =>
      records(record(provider.definition).model_profiles).map((model) => ({
        value: `${text(provider.id)}/${text(model.name)}`,
        label: `${text(model.name)} · ${text(record(provider.definition).name)}`,
      })),
    );
}
