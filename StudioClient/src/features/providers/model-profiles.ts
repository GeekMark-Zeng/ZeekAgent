import type { ModelProfile as ContractModel } from "../../../packages/client-sdk/generated/models/ModelProfile";
import { record, records, text, type RecordValue } from "../../../packages/client-core/records";
import { modelProfileIssues } from "../../../packages/client-core/model-rules";
export type ModelProfile = ContractModel & {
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
  const model = record(value);
  return {
    ...emptyModel(),
    ...model,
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
