export const stateTransferVersion = 1;
export const maximumStateBytes = 16 * 1024 * 1024;
const keys = new Set([
  "zeek-studio-theme",
  "zeek-studio-appearance",
  "zeek-studio-dock-layout",
  "zeek-studio-explorer-width",
  "zeek-studio-workflow-inspector-width",
]);

export function transferableKey(key: string): boolean {
  return keys.has(key) || /^zeek-studio-(workflow|jobs):[^\u0000-\u001f]{1,1024}$/.test(key);
}

export function validateStateEntries(value: unknown): Record<string, string> {
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw new Error("Invalid desktop state entries.");
  const entries = Object.entries(value);
  if (entries.length > 4096) throw new Error("Desktop state has too many entries.");
  for (const [key, content] of entries) {
    if (!transferableKey(key) || typeof content !== "string")
      throw new Error("Desktop state contains an unsupported entry.");
  }
  const sorted = Object.fromEntries(entries.sort(([a], [b]) => a.localeCompare(b, "en")));
  if (new TextEncoder().encode(JSON.stringify(sorted)).length > maximumStateBytes)
    throw new Error("Desktop state exceeds its size limit.");
  return sorted as Record<string, string>;
}

export function captureState(storage: Storage): Record<string, string> {
  const result: Record<string, string> = {};
  for (let index = 0; index < storage.length; index++) {
    const key = storage.key(index);
    if (key && transferableKey(key)) result[key] = storage.getItem(key)!;
  }
  return validateStateEntries(result);
}

export function importState(storage: Storage, entries: Record<string, string>, identity: string) {
  const marker = "zeek-studio-state-import";
  if (storage.getItem(marker)) return;
  const valid = validateStateEntries(entries);
  for (const [key, value] of Object.entries(valid)) {
    const existing = storage.getItem(key);
    if (existing !== null && existing !== value)
      throw new Error("Existing desktop preferences conflict with the migration. No state was changed.");
  }
  const added: string[] = [];
  try {
    for (const [key, value] of Object.entries(valid)) {
      if (storage.getItem(key) === null) {
        added.push(key);
        storage.setItem(key, value);
      }
    }
    storage.setItem(marker, identity);
  } catch (error) {
    for (const key of added) storage.removeItem(key);
    throw error;
  }
}
