import { join, resolve } from "node:path";

export const root = resolve(import.meta.dirname, "..");

export function layout(base = root) {
  return {
    core: join(base, "CoreService"),
    studio: join(base, "StudioClient"),
    api: join(base, "contracts", "api"),
    reference: join(base, "Docs", "reference", "api"),
    artifacts: join(base, ".dev"),
  };
}
