// Build an offline, data-only index. Never forward upstream request options or credentials.
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { resolve } from "node:path";

const root = resolve(import.meta.dirname, "../..");
const input = process.argv[2];
if (!input) throw Error("Expected a local snapshot of https://models.dev/api.json");
const raw = await readFile(input);
const snapshot = JSON.parse(raw);
const entries = (obj) => Object.entries(obj).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
const valid = (n) => Number.isSafeInteger(n) && n > 0;
const bool = (v) => (typeof v === "boolean" ? v : undefined);
const variants = new Map();
const endpoints = new Map();
const providers = [];
let total = 0;
for (const [id, vendor] of entries(snapshot)) {
  if (id !== vendor.id || !/^[a-z0-9][a-z0-9_.-]*$/i.test(id)) continue;
  const names = new Map();
  for (const [name, model] of entries(vendor.models)) {
    if (name !== model.id || name === "__proto__" || name.length > 256 || /[\x00-\x1f]/.test(name)) continue;
    const { input, output } = model.modalities ?? {};
    if (!input?.includes("text") || !output?.includes("text")) continue;
    if (/(?:^|[./_-])(?:embed(?:ding)?s?|rerank(?:er)?|lyria|moderation)(?:$|[./_-])/i.test(name)) continue;
    const limits = model.limit;
    if (!valid(limits?.context) || !valid(limits.output) || limits.context <= limits.output) continue;
    const levels = model.reasoning_options?.find((o) => o.type === "effort")?.values;
    const profile = JSON.stringify([
      limits.context,
      limits.output,
      input.includes("image"),
      bool(model.tool_call),
      bool(model.structured_output),
      bool(model.reasoning),
      model.reasoning === true &&
      Array.isArray(levels) &&
      levels.every((v) => typeof v === "string" && /^[a-z][a-z0-9_-]{0,31}$/.test(v))
        ? [...new Set(levels)]
        : undefined,
    ]);
    if (!variants.has(profile)) variants.set(profile, variants.size);
    names.set(name, variants.get(profile));
  }
  if (!names.size) continue;
  total += names.size;
  providers.push(JSON.stringify(id) + ":" + JSON.stringify(Object.fromEntries(names)));
  if (vendor.api?.startsWith("https://") && !/[{}$]/.test(vendor.api)) {
    const url = new URL(vendor.api);
    if (url.search || url.hash || url.username || url.password) continue;
    const key = url.href.replace(/\/+$/, "");
    endpoints.set(key, endpoints.has(key) ? null : id);
  }
}
const sdk = {};
for (const vendor of ["openai", "anthropic"]) {
  const filename = resolve(root, "resources/providers/model-profiles/langchain-" + vendor + ".json");
  const { profiles } = JSON.parse(await readFile(filename, "utf8"));
  sdk[vendor] = Object.fromEntries(
    entries(profiles)
      .filter(([, model]) => model.text_outputs && model.max_input_tokens > model.max_output_tokens)
      .map(([name, m]) => [
        name,
        {
          context_window_tokens: m.max_input_tokens,
          max_output_tokens: m.max_output_tokens,
          vision: m.image_inputs,
          tool_calling: m.tool_calling,
          structured_output: m.structured_output,
          reasoning: m.reasoning_output,
          reasoning_effort_levels: m.reasoning_effort_levels,
          reasoning_effort_default: m.reasoning_effort_default,
        },
      ]),
  );
}
const data = [
  '"sdk":' + JSON.stringify(sdk),
  '"sha256":' + JSON.stringify(createHash("sha256").update(raw).digest("hex")),
  '"endpoints":' + JSON.stringify(Object.fromEntries([...endpoints].filter(([, v]) => v))),
  '"providers":{\n' + providers.join(",\n") + "\n}",
  '"profiles":[\n' + [...variants.keys()].map((v, i) => (i && i % 3 === 0 ? "\n" : "") + v).join(",") + "\n]",
];
const result = "{\n" + data.join(",\n") + "\n}\n";
const path = resolve(root, "packages/client-core/providers/reference/catalog.json");
if (process.argv.includes("--check")) {
  if ((await readFile(path, "utf8")) !== result) throw Error("Reference snapshot changed.");
} else await writeFile(path, result);
console.log(providers.length, "providers,", total, "text models,", variants.size, "profiles");
