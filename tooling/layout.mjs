import { join, resolve } from "node:path";

export const root = resolve(import.meta.dirname, "..");

export function layout(base = root) {
  return {
    resources: join(base, "resources"),
    repository: base,
    studio: join(base, "apps", "studio"),
    desktop: join(base, "apps", "desktop"),
    api: join(base, "contracts", "api"),
    reference: join(base, "docs", "reference", "api"),
    artifacts: join(base, ".dev"),
  };
}
