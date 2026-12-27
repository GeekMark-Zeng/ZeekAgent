import { records, text, type RecordValue } from "../records";
import { official, imageFormats, openaiSnapshots } from "./reference/official";
import data from "./reference/catalog.json";

interface Index {
  sdk: Record<string, Record<string, RecordValue>>;
  endpoints: Record<string, string>;
  providers: Record<string, Record<string, number>>;
  profiles: unknown[][];
}
const index: Index = data;
const own = <T>(map: Record<string, T>, key: string) => (Object.hasOwn(map, key) ? map[key] : undefined);
const routes: Record<string, string> = {
  chatanthropictools: "anthropic",
  chatgooglegenerativeai: "google",
  chatvertexai: "google-vertex",
  chatanthropicvertex: "google-vertex-anthropic",
  chatbedrock: "amazon-bedrock",
  chatcloudflareworkersai: "cloudflare-workers-ai",
  chatfireworks: "fireworks-ai",
  chatmistralai: "mistral",
  chatmoonshot: "moonshotai",
  chatqwen: "alibaba",
  chatqwq: "alibaba",
  chattogether: "togetherai",
  modelscopechatendpoint: "modelscope",
  "snowflake-cortex-rest-api": "snowflake-cortex",
};
const hosts: Record<string, string> = {
  "api.openai.com": "openai",
  "api.anthropic.com": "anthropic",
  "api.deepseek.com": "deepseek",
  "generativelanguage.googleapis.com": "google",
  "api.x.ai": "xai",
  "api.mistral.ai": "mistral",
  "api.groq.com": "groq",
  "api.cohere.com": "cohere",
  "api.perplexity.ai": "perplexity",
  "api.moonshot.cn": "moonshotai-cn",
  "api.moonshot.ai": "moonshotai",
  "dashscope.aliyuncs.com": "alibaba-cn",
  "dashscope-intl.aliyuncs.com": "alibaba",
};

function providerKey(definition: RecordValue) {
  const route = text(definition.integration_id);
  if (
    definition.sdk_runtime_ref ||
    [
      "azurechatopenai",
      "azureaichatcompletionsmodel",
      "chatdatabricks",
      "chatrunpod",
      "chatocimodeldeployment",
    ].includes(route)
  )
    return "";
  const base = text(definition.base_url);
  if (base) {
    try {
      const url = new URL(base);
      if (url.protocol === "https:" && !url.username && !url.password && !url.port) {
        const exact = own(index.endpoints, url.href.replace(/\/+$/, "")) ?? own(hosts, url.hostname);
        if (exact) return exact;
      }
    } catch {
      return "";
    }
    // A compatible service may publish a different model under the same ID.
    if (!route || route === "chatopenai" || route === "chatanthropic") return "";
  }
  if (!route && !base) {
    if (definition.protocol === "openai_chat" || definition.protocol === "openai_responses") return "openai";
    if (definition.protocol === "anthropic_messages") return "anthropic";
    if (definition.protocol === "google_genai") return "google";
  }
  return own(routes, route) ?? route.replace(/^chat/, "");
}

function lookup(vendor: string, name: string): RecordValue {
  const models = own(index.providers, vendor);
  const position = models && own(models, name);
  if (position === undefined) return {};
  const [
    context_window_tokens,
    max_output_tokens,
    vision,
    tool_calling,
    structured_output,
    reasoning,
    reasoning_effort_levels,
  ] = index.profiles[position];
  return {
    context_window_tokens,
    max_output_tokens,
    vision,
    tool_calling,
    structured_output,
    reasoning,
    reasoning_effort_levels,
  };
}

// Work with discovery-shaped data locally. Only discoveredProfile projects
// these fields onto a user-editable execution profile.
export function modelDefaults(definition: RecordValue, candidate: RecordValue): RecordValue {
  const vendor = providerKey(definition);
  const name = text(candidate.name).trim();
  const id =
    vendor === "openai"
      ? (own(openaiSnapshots, name) ?? name)
      : vendor === "google"
        ? name.replace(/^models\//, "")
        : name;
  const result: RecordValue = { ...candidate };
  const origins = new Map<string, RecordValue>();
  for (const source of records(candidate.metadata_sources)) {
    if (Array.isArray(source.fields))
      for (const key of source.fields) if (typeof key === "string") origins.set(key, source);
  }
  const fields = [
    "context_window_tokens",
    "max_input_tokens",
    "context_window_kind",
    "max_output_tokens",
    "vision",
    "tool_calling",
    "structured_output",
    "reasoning",
    "reasoning_effort_levels",
    "reasoning_effort_default",
    "image_media_types",
    "input_modalities",
    "output_modalities",
  ];
  const api = { kind: "provider" };
  const docs = { kind: "official" };
  const catalog = { kind: "catalog" };
  const supported = (key: string) =>
    result[key] != null &&
    (!key.endsWith("_tokens") || (Number.isSafeInteger(result[key]) && Number(result[key]) > 0));
  for (const key of fields) {
    const source = origins.get(key);
    const sdkVendor = /^langchain[-_](openai|anthropic)$/.exec(text(source?.label))?.[1];
    if (source?.kind === "sdk" && sdkVendor && sdkVendor !== vendor) delete result[key];
    if (!supported(key)) origins.delete(key);
    else if (!origins.has(key)) origins.set(key, api);
  }
  if (!supported("context_window_tokens") && supported("max_input_tokens")) {
    result.context_window_tokens = result.max_input_tokens;
    result.context_window_kind = "input";
    origins.set("context_window_tokens", api);
    origins.set("context_window_kind", api);
  }
  if (result.vision == null && Array.isArray(result.image_media_types) && result.image_media_types.length) {
    result.vision = true;
    origins.set("vision", origins.get("image_media_types") ?? api);
  }
  if (
    result.reasoning == null &&
    (text(result.reasoning_effort_default) ||
      (Array.isArray(result.reasoning_effort_levels) && result.reasoning_effort_levels.length))
  ) {
    result.reasoning = true;
    origins.set(
      "reasoning",
      origins.get("reasoning_effort_levels") ?? origins.get("reasoning_effort_default") ?? api,
    );
  }
  if (result.vision == null && Array.isArray(result.input_modalities) && result.input_modalities.length) {
    result.vision = result.input_modalities.includes("image");
    origins.set("vision", origins.get("input_modalities") ?? api);
  }
  function apply(values: RecordValue, source: RecordValue) {
    for (const [key, value] of Object.entries(values)) {
      if (value == null || (supported(key) && !(source === docs && origins.get(key)?.kind === "sdk"))) continue;
      if (key === "context_window_kind" && origins.get("context_window_tokens") !== source) continue;
      result[key] = value;
      origins.set(key, source);
    }
  }
  if (vendor && (!Array.isArray(result.output_modalities) || result.output_modalities.includes("text"))) {
    apply(official(vendor, id, text(definition.protocol)), docs);
    apply(lookup(vendor, id), catalog);
    const reference = own(index.sdk, vendor);
    if (reference) apply(own(reference, id) ?? {}, { kind: "sdk", label: "langchain-" + vendor });
    if (result.vision === true) apply({ image_media_types: imageFormats(vendor) }, docs);
  }
  if (
    origins.get("reasoning_effort_default")?.kind === "provider" &&
    origins.get("reasoning_effort_levels")?.kind !== "provider" &&
    Array.isArray(result.reasoning_effort_levels) &&
    !result.reasoning_effort_levels.includes(result.reasoning_effort_default)
  ) {
    delete result.reasoning_effort_levels;
    origins.delete("reasoning_effort_levels");
  }
  const omit = (key: string) => {
    delete result[key];
    origins.delete(key);
  };
  if (result.vision === false) omit("image_media_types");
  if (result.reasoning === false) {
    omit("reasoning_effort_levels");
    omit("reasoning_effort_default");
  }
  if (
    Array.isArray(result.reasoning_effort_levels) &&
    result.reasoning_effort_levels.length &&
    !result.reasoning_effort_levels.includes(result.reasoning_effort_default)
  )
    omit("reasoning_effort_default");
  const groups = new Map<RecordValue, string[]>();
  for (const [key, source] of origins) {
    const values = groups.get(source) ?? [];
    values.push(key);
    groups.set(source, values);
  }
  result.metadata_sources = [...groups].map(([source, fields]) => ({ ...source, fields }));
  return result;
}
