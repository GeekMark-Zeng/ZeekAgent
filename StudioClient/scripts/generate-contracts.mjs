import { readFile, writeFile, mkdir } from "node:fs/promises";
import { resolve, dirname, relative } from "node:path";
import { layout } from "../../tooling/layout.mjs";
import { createHash } from "node:crypto";

const { studio: root, api, reference } = layout();
const source = resolve(api, "openapi/openapi.json");
const raw = await readFile(source, "utf8");
const spec = JSON.parse(raw);
const translations = JSON.parse(await readFile(resolve(reference, "schema-notes.zh-CN.json"), "utf8"));
function description(source, zh) {
  if (!zh || !source) return source;
  const translated = Object.hasOwn(translations, source) && translations[source];
  if (typeof translated !== "string" || !translated.trim())
    throw new Error(`Missing Chinese API description: ${source.slice(0, 100)}`);
  return translated;
}
const check = process.argv.includes("--check");
const changed = [];
async function output(name, content) {
  const target = resolve(root, name);
  if (check) {
    if ((await readFile(target, "utf8").catch(() => "")) !== content)
      changed.push(name);
  } else {
    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, content);
  }
}
const json = (value) => JSON.stringify(value);
const digest = (text) => createHash("sha256").update(text).digest("hex");
const ref = (value) =>
  value?.$ref
    ? value.$ref
        .split("/")
        .slice(1)
        .reduce((v, k) => v[k], spec)
    : value;
function typeOf(schema) {
  if (schema == null || schema === true) return "unknown";
  if (schema === false) return "never";
  if (schema.not === true || (schema.not && typeof schema.not === "object" && Object.keys(schema.not).length === 0))
    return "never";
  if (schema.$ref) return `Schemas[${json(schema.$ref.split("/").at(-1))}]`;
  if (Object.hasOwn(schema, "const")) return json(schema.const);
  if (schema.enum) return schema.enum.map(json).join(" | ") || "never";
  if (schema.oneOf || schema.anyOf) {
    const { oneOf, anyOf, ...own } = schema;
    const union = `(${(oneOf || anyOf).map(typeOf).join(" | ")})`;
    return own.properties || own.type ? `(${typeOf(own)} & ${union})` : union;
  }
  if (schema.allOf) {
    const { allOf, ...own } = schema;
    const parts = [
      ...(own.properties || own.type ? [typeOf(own)] : []),
      ...allOf.map(typeOf),
    ].filter((part) => part !== "unknown");
    return parts.length ? `(${parts.join(" & ")})` : "unknown";
  }
  if (Array.isArray(schema.type))
    return schema.type.map((type) => typeOf({ ...schema, type })).join(" | ");
  if (schema.type === "null") return "null";
  if (schema.type === "boolean") return "boolean";
  if (["number", "integer"].includes(schema.type)) return "number";
  if (schema.type === "string") return "string";
  if (schema.type === "array") return `Array<${typeOf(schema.items)}>`;
  if (schema.type === "object" || schema.properties) {
    const fields = Object.entries(schema.properties || {}).map(
      ([name, value]) =>
        `${json(name)}${schema.required?.includes(name) ? "" : "?"}: ${typeOf(value)}`,
    );
    if (
      schema.additionalProperties &&
      typeof schema.additionalProperties === "object"
    )
      fields.push(`[key: string]: ${typeOf(schema.additionalProperties)}`);
    else if (schema.additionalProperties !== false)
      fields.push("[key: string]: unknown");
    return fields.length
      ? `{ ${fields.join("; ")} }`
      : "Record<string, never>";
  }
  return "unknown";
}
function parameterType(parameters, location) {
  return `{ ${parameters
    .filter((p) => p.in === location)
    .map((p) => `${json(p.name)}${p.required ? "" : "?"}: ${typeOf(p.schema)}`)
    .join("; ")} }`;
}
const operations = [];
for (const [path, item] of Object.entries(spec.paths)) {
  for (const method of [
    "get",
    "post",
    "patch",
    "put",
    "delete",
    "head",
    "options",
  ]) {
    const operation = item[method];
    if (!operation?.operationId) continue;
    const parameters = [
      ...(item.parameters || []),
      ...(operation.parameters || []),
    ].map(ref);
    const request = ref(operation.requestBody);
    const content = request?.content || {};
    const body = content["application/json"]?.schema ?? content["multipart/form-data"]?.schema ?? null;
    operations.push({
      id: operation.operationId,
      method: method.toUpperCase(),
      path,
      group: operation.tags?.[0] || path.split("/")[3],
      summary: operation.summary || operation.operationId,
      description: operation.description || "",
      parameters,
      body: body === false ? { not: {} } : body === true ? {} : body,
      body_required: request?.required || false,
      content_type: Object.keys(content)[0] || null,
      responses: Object.fromEntries(
        Object.entries(operation.responses).map(([status, response]) => [
          status,
          ref(response),
        ]),
      ),
    });
  }
}
const ids = operations.map((operation) => operation.id);
if (new Set(ids).size !== ids.length)
  throw new Error("Duplicate operation identifiers");
await output(
  "packages/client-sdk/generated/operations.json",
  `[\n${operations.map(({ responses, ...request }) => json(request)).join(",\n")}\n]\n`,
);
await output(
  "packages/client-sdk/generated/manifest.json",
  JSON.stringify(
    {
      version: spec.info.version,
      sha256: digest(raw),
      operations: operations.length,
      paths: Object.keys(spec.paths).length,
      models: Object.keys(spec.components.schemas).length,
    },
    null,
    2,
  ) + "\n",
);
const schemas = Object.entries(spec.components.schemas);
const batches = [];
for (let i = 0; i < schemas.length; i += 40) {
  const name = `schemas-${i / 40}.json`;
  batches.push(name);
  await output(
    `packages/client-sdk/generated/${name}`,
    `{\n${schemas
      .slice(i, i + 40)
      .map(([key, value]) => `${json(key)}:${json(value)}`)
      .join(",\n")}\n}\n`,
  );
}
await output(
  "packages/client-sdk/generated/schemas.ts",
  `${batches.map((file, i) => `import part${i} from "./${file}";`).join("\n")}\nexport const schemas: Record<string, unknown> = Object.assign({}, ${batches.map((_, i) => `part${i}`).join(", ")});\n`,
);
for (const [name, schema] of schemas) {
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name))
    throw new Error(`Unsupported type name: ${name}`);
  await output(
    `packages/client-sdk/generated/models/${name}.ts`,
    `// Generated from CoreService OpenAPI. Do not edit.\nimport type { Schemas } from "../models";\nexport type ${name} = ${typeOf(schema)};\n`,
  );
}
await output(
  "packages/client-sdk/generated/models.ts",
  `// Generated from CoreService OpenAPI. Do not edit.\nexport interface Schemas {\n${schemas.map(([name]) => `  ${name}: import("./models/${name}").${name};`).join("\n")}\n}\n`,
);
await output(
  "packages/client-sdk/generated/operation-types.ts",
  `// Generated from CoreService OpenAPI. Do not edit.\nimport type { Schemas } from "./models";\nexport interface Operations {\n${operations
    .map((o) => {
      const success = Object.entries(o.responses)
        .filter(([status]) => /^2/.test(status))
        .map(([, v]) => typeOf(v.content?.["application/json"]?.schema));
      return `  ${o.id}: { path: ${parameterType(o.parameters, "path")}; query: ${parameterType(o.parameters, "query")}; body: ${o.body ? typeOf(o.body) : "never"}; response: ${[...new Set(success)].join(" | ") || "unknown"} };`;
    })
    .join("\n")}\n}\nexport type OperationId = keyof Operations;\n`,
);
function tableText(value) {
  return String(value).replaceAll("|", "\\|").replace(/\r?\n/g, " ");
}
const constraints = [
  "format",
  "minimum",
  "maximum",
  "exclusiveMinimum",
  "exclusiveMaximum",
  "multipleOf",
  "minLength",
  "maxLength",
  "pattern",
  "minItems",
  "maxItems",
  "uniqueItems",
  "readOnly",
  "writeOnly",
  "deprecated",
];
function fieldNotes(schema) {
  const notes = schema.description ? [schema.description] : [];
  if (Object.hasOwn(schema, "default"))
    notes.push(`default: ${json(schema.default)}`);
  for (const name of constraints) {
    if (Object.hasOwn(schema, name))
      notes.push(`${name}: ${json(schema[name])}`);
  }
  return tableText(notes.join("; "));
}
function directory(name, title, zh, entries, key, render) {
  const locale = zh ? "[English](" + name + ".md)" : "[\u7b80\u4f53\u4e2d\u6587](" + name + ".zh-CN.md)";
  const guide = zh ? "[\u63a5\u53e3\u6307\u5357](api-reference.zh-CN.md)" : "[API guide](api-reference.md)";
  const lines = ["---", "status: current", "reviewed: 2026-12-19", "---", "", "# " + title, "",
    locale + " \u00b7 " + guide + " \u00b7 [OpenAPI " + spec.info.version + "](../../../contracts/api/openapi/openapi.json)", "",
    zh ? "\u70b9\u51fb\u5c55\u5f00\u3002\u5b57\u6bb5\u540d\u3001\u7c7b\u578b\u548c\u7ea6\u675f\u952e\u4e0e\u673a\u5668\u5951\u7ea6\u4e00\u81f4\uff0c\u5b8c\u6574\u6761\u4ef6\u89c1 OpenAPI\u3002"
      : "Expand a group below. See the OpenAPI contract for complete conditions.", ""];
  for (const [label, group] of Object.entries(Object.groupBy(entries, key))) {
    lines.push(`<details>\n<summary>${label} \u00b7 ${group.length}</summary>\n`);
    render(lines, group);
    lines.push("", "</details>", "");
  }
  return output(relative(root, resolve(reference, name + (zh ? ".zh-CN.md" : ".md"))).replaceAll("\\", "/"), lines.join("\n"));
}

for (const zh of [false, true]) {
  const routes = Object.keys(spec.paths).length;
  const title = zh ? `HTTP \u63a5\u53e3 \u00b7 ${operations.length} \u4e2a\u64cd\u4f5c \u00b7 ${routes} \u6761\u8def\u5f84`
    : `HTTP \u00b7 ${operations.length} operations \u00b7 ${routes} paths`;
  await directory("operations", title, zh, operations, o => o.group, (lines, group) => {
    lines.push(zh ? "| \u64cd\u4f5c | \u65b9\u6cd5 | \u8def\u5f84 |" : "| Operation | Method | Path |", "|---|---|---|");
    for (const o of group) {
      lines.push(`| <a id="${o.id.toLowerCase()}"></a>${o.id} | ${o.method} | \`${o.path}\` |`);
    }
  });
  const heading = zh ? `\u5b57\u6bb5\u7d22\u5f15 \u00b7 ${schemas.length} \u4e2a\u6a21\u578b` : `Fields \u00b7 ${schemas.length} models`;
  await directory("api-models", heading, zh, schemas, ([name]) => name[0].toUpperCase(), (lines, group) => {
    for (const [name, schema] of group) {
      lines.push(`## ${name}`, "");
      if (schema.description) lines.push(description(schema.description, zh), "");
      if (!schema.properties) {
        lines.push((zh ? "\u7c7b\u578b " : "Type ") + "\x60" + tableText(typeOf(schema)) + "\x60", "");
        continue;
      }
      const extra = json(schema.additionalProperties ?? true);
      const conditions = ["allOf", "oneOf", "anyOf", "if", "dependentSchemas"].filter(k => Object.hasOwn(schema, k));
      lines.push(zh ? `\u989d\u5916\u5c5e\u6027 \`${extra}\` \u00b7 \u6761\u4ef6 ${conditions.join(", ") || "\u65e0"}`
        : `Additional properties \`${extra}\` \u00b7 Conditions ${conditions.join(", ") || "none"}`, "",
        zh ? "| \u5b57\u6bb5 | \u5fc5\u586b | \u7c7b\u578b | \u8bf4\u660e\u4e0e\u7ea6\u675f |" : "| Field | Required | Type | Description and constraints |",
        "|---|---|---|---|");
      for (const [field, value] of Object.entries(schema.properties)) {
        const required = schema.required?.includes(field);
        const marker = zh ? (required ? "\u662f" : "\u5426") : (required ? "yes" : "no");
        const notes = fieldNotes({ ...value, description: description(value.description, zh) });
        lines.push(`| ${tableText(field)} | ${marker} | \`${tableText(typeOf(value))}\` | ${notes} |`);
      }
      lines.push("");
    }
  });
}
if (changed.length)
  throw new Error(`Generated contract drift: ${changed.join(", ")}`);
console.log(
  `${check ? "Verified" : "Generated"} ${operations.length} operations, ${schemas.length} models (${relative(root, source)}).`,
);
