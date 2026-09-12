export type RecordValue = Record<string, unknown>;
export function record(value: unknown): RecordValue {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as RecordValue)
    : {};
}
export function records(value: unknown): RecordValue[] {
  return Array.isArray(value) ? value.map(record) : [];
}
export function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}
export function number(value: unknown, fallback = 0): number {
  return typeof value === "number" ? value : fallback;
}
export function items(value: unknown) {
  return records(record(value).items);
}
export function sourceLabel(value: unknown): string {
  const scope = text(record(value).scope);
  if (scope.startsWith("workspace")) return "Project";
  if (scope.startsWith("user")) return "User";
  if (scope === "builtin") return "Built-in";
  return scope || text(value);
}
export function nameOf(value: unknown): string {
  const row = record(value);
  return (
    text(row.title) ||
    text(row.name) ||
    text(record(row.definition).name) ||
    text(row.id)
  );
}
export function versionHeaders(
  value: unknown,
  etag?: string,
): Record<string, string> {
  const version = record(value).version;
  return etag
    ? { "If-Match": etag }
    : typeof version === "number"
      ? { "If-Match": `"${version}"` }
      : {};
}
export function stableKey(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableKey).join(",")}]`;
  if (value && typeof value === "object")
    return `{${Object.entries(value)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, v]) => `${JSON.stringify(k)}:${stableKey(v)}`)
      .join(",")}}`;
  return JSON.stringify(value) ?? "null";
}
