import type { ModelProfile as ContractModel } from "../../contracts/models/ModelProfile";
import { record, records, text, type RecordValue } from "../../state/records";
export interface ModelProfile extends ContractModel {
  reasoning: boolean;
  image_media_types: string[];
}
export const emptyModel = (): ModelProfile => ({
  name: "",
  max_input_tokens: 0,
  max_output_tokens: 0,
  vision: false,
  tool_calling: false,
  structured_output: false,
  reasoning: false,
  image_media_types: [],
  capability_source: "declared",
});
export function profile(value: unknown): ModelProfile {
  return { ...emptyModel(), ...record(value) } as ModelProfile;
}
export function replaceProfile(
  definition: RecordValue,
  next: ModelProfile,
  originalName?: string,
) {
  const models = records(definition.model_profiles);
  if (!next.name.trim()) throw new Error("A model ID is required.");
  if (
    !Number.isInteger(next.max_input_tokens) ||
    next.max_input_tokens < 1 ||
    !Number.isInteger(next.max_output_tokens) ||
    next.max_output_tokens < 1
  )
    throw new Error("Enter positive integer input and output token limits.");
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
