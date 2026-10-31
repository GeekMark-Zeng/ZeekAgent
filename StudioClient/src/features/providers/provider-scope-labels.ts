const reasons: Record<string, string> = {
  target_name_conflict:
    "A provider with this name already exists at the destination.",
  target_provider_id_conflict:
    "A provider with this identity already exists at the destination.",
  configuration:
    "A configuration outside the destination project still uses this provider.",
  fallback:
    "A fallback outside the destination project still uses this provider.",
  wrapper:
    "A wrapper outside the destination project still uses this provider.",
  session:
    "A session outside the destination project still uses this provider.",
  run: "An unfinished run still uses this provider. Finish or cancel it before migration.",
  task: "An unfinished agent task still uses this provider.",
  job: "A background job still uses this provider.",
  agent: "An agent definition still uses this provider.",
  workflow: "A retained workflow version still uses this provider.",
  workflow_reference: "A retained workflow version still uses this provider.",
  credential_unavailable:
    "A required credential is unavailable in the source scope.",
  target_model_dependency:
    "A model dependency is unavailable in the destination scope.",
};

export function scopeBlocker(value: string) {
  const separator = value.indexOf(":");
  const kind = separator < 0 ? value : value.slice(0, separator);
  return {
    label: reasons[kind] || "A dependency prevents this migration.",
    detail: separator < 0 ? "" : value.slice(separator + 1),
  };
}
