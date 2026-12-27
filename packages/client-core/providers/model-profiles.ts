import type { ModelProfile as ContractModel } from "../../client-sdk/generated/models/ModelProfile";
import { record, records, text, type RecordValue } from "../records";
import { modelProfileIssues } from "../settings/model-rules";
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
export function modelDraftIssue(model: ModelProfile) {
  if (!model.name.trim()) return "A model ID is required.";
  if (!model.context_window_tokens && !model.max_output_tokens)
    return "No token limits are available. Check the model ID or enter the limits published for this deployment.";
  if (!model.context_window_tokens) return "Enter the context limit published for this deployment.";
  if (!model.max_output_tokens) return "Enter the output limit published for this deployment.";
  return modelProfileIssues(model)[0] ?? "";
}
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

export function visibleModelRef(reference: unknown) {
  return text(reference).replace(/^provider_[0-9a-f]{32}\//, "");
}

/** Map a saved selection to an option for display only. Provider names can
 * be encoded. The remainder, including a nested model ID, is opaque. */
export function catalogModelRef(providers: RecordValue[], reference: unknown) {
  const saved = text(reference);
  const split = saved.indexOf("/");
  if (split < 1) return saved;
  const key = saved.slice(0, split);
  let decoded: string;
  try {
    decoded = decodeURIComponent(key);
  } catch {
    return saved;
  }
  if (
    decoded.includes("/") ||
    /%[\da-f]{2}/i.test(decoded) ||
    (decoded !== key &&
      providers.some(
        (row) => row.id === key || record(row.definition).name === key,
      ))
  )
    return saved;
  const matches = providers.filter(
    (row) => row.id === decoded || record(row.definition).name === decoded,
  );
  // A disabled workspace override still shadows the user provider.
  const local = matches.filter((row) =>
    text(record(row.source).scope).startsWith("workspace"),
  );
  const choices = local.length ? local : matches;
  if (choices.length !== 1) return saved;
  const selected = choices[0];
  const modelName = saved.slice(split + 1);
  if (
    !selected.id ||
    selected.enabled === false ||
    !records(record(selected.definition).model_profiles).some(
      (model) => model.name === modelName,
    )
  )
    return saved;
  return text(selected.id) + saved.slice(split);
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
