import { editableValues, getOperation } from "../../../packages/client-core/schema-values";
import { record, stableKey, type RecordValue } from "../../../packages/client-core/records";
export function settingsChanges(base: RecordValue, draft: RecordValue) {
  return Object.fromEntries(
    Object.entries(
      editableValues(getOperation("patchServiceSettings").body, draft),
    ).filter(([key, value]) => stableKey(base[key]) !== stableKey(value)),
  );
}
export function setNestedModel(
  settings: RecordValue,
  group: string,
  key: string,
  value: string | null,
) {
  return { ...settings, [group]: { ...record(settings[group]), [key]: value } };
}
