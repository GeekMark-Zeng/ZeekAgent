import { readFile, writeFile, mkdir } from "node:fs/promises";
import { resolve, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "../CoreService/docs/api/openapi/openapi.json");
const raw = await readFile(source, "utf8");
const spec = JSON.parse(raw);
const check = process.argv.includes("--check");
const changed = [];
async function output(name, content) {
  const target = resolve(root, name);
  if (check) {
    if (await readFile(target, "utf8").catch(() => "") !== content) changed.push(name);
  } else {
    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, content);
  }
}
const json = (value) => JSON.stringify(value);
const digest = (text) => createHash("sha256").update(text).digest("hex");
const ref = (value) => value?.$ref ? value.$ref.split("/").slice(1).reduce((v, k) => v[k], spec) : value;
function typeOf(schema) {
  if (!schema || schema === true) return "unknown";
  if (schema === false) return "never";
  if (schema.$ref) return `Schemas[${json(schema.$ref.split("/").at(-1))}]`;
  if (Object.hasOwn(schema, "const")) return json(schema.const);
  if (schema.enum) return schema.enum.map(json).join(" | ") || "never";
  if (schema.oneOf || schema.anyOf) {
    const {oneOf,anyOf,...own}=schema;
    const union=`(${(oneOf||anyOf).map(typeOf).join(" | ")})`;
    return own.properties||own.type?`(${typeOf(own)} & ${union})`:union;
  }
  if (schema.allOf) {
    const {allOf,...own}=schema;
    const parts=[...(own.properties||own.type?[typeOf(own)]:[]),...allOf.map(typeOf)].filter(part=>part!=="unknown");
    return parts.length?`(${parts.join(" & ")})`:"unknown";
  }
  if (Array.isArray(schema.type)) return schema.type.map((type) => typeOf({ ...schema, type })).join(" | ");
  if (schema.type === "null") return "null";
  if (schema.type === "boolean") return "boolean";
  if (["number", "integer"].includes(schema.type)) return "number";
  if (schema.type === "string") return "string";
  if (schema.type === "array") return `Array<${typeOf(schema.items)}>`;
  if (schema.type === "object" || schema.properties) {
    const fields = Object.entries(schema.properties || {}).map(([name, value]) => `${json(name)}${schema.required?.includes(name) ? "" : "?"}: ${typeOf(value)}`);
    if (schema.additionalProperties && typeof schema.additionalProperties === "object") fields.push(`[key: string]: ${typeOf(schema.additionalProperties)}`);
    else if (schema.additionalProperties !== false) fields.push("[key: string]: unknown");
    return fields.length ? `{ ${fields.join("; ")} }` : "Record<string, unknown>";
  }
  return "unknown";
}
function parameterType(parameters, location) {
  return `{ ${parameters.filter((p) => p.in === location).map((p) => `${json(p.name)}${p.required ? "" : "?"}: ${typeOf(p.schema)}`).join("; ")} }`;
}
const operations = [];
for (const [path, item] of Object.entries(spec.paths)) {
  for (const method of ["get", "post", "patch", "put", "delete", "head", "options"]) {
    const operation = item[method];
    if (!operation?.operationId) continue;
    const parameters = [...(item.parameters || []), ...(operation.parameters || [])].map(ref);
    const request = ref(operation.requestBody);
    const content = request?.content || {};
    operations.push({
      id: operation.operationId, method: method.toUpperCase(), path,
      group: operation.tags?.[0] || path.split("/")[3],
      summary: operation.summary || operation.operationId,
      description: operation.description || "", parameters,
      body: content["application/json"]?.schema || content["multipart/form-data"]?.schema || null,
      body_required: request?.required || false,
      content_type: Object.keys(content)[0] || null,
      responses: Object.fromEntries(Object.entries(operation.responses).map(([status, response]) => [status, ref(response)])),
    });
  }
}
const ids = operations.map((operation) => operation.id);
if (new Set(ids).size !== ids.length) throw new Error("Duplicate operation identifiers");
await output("src/contracts/operations.json", `[\n${operations.map(({responses,...request})=>json(request)).join(",\n")}\n]\n`);
await output("src-tauri/contract/operations.json", `[\n${operations.map((o) => json({ id:o.id, method:o.method, path:o.path, parameters:o.parameters.map(({name, in:location, required})=>({name,location,required:!!required})), content_type:o.content_type })).join(",\n")}\n]\n`);
await output("src/contracts/manifest.json", JSON.stringify({version:spec.info.version,sha256:digest(raw),operations:operations.length,paths:Object.keys(spec.paths).length,models:Object.keys(spec.components.schemas).length},null,2)+"\n");
const schemas = Object.entries(spec.components.schemas);
const batches = [];
for (let i = 0; i < schemas.length; i += 40) {
  const name = `schemas-${i / 40}.json`;
  batches.push(name);
  await output(`src/contracts/${name}`, `{\n${schemas.slice(i, i+40).map(([key,value])=>`${json(key)}:${json(value)}`).join(",\n")}\n}\n`);
}
await output("src/contracts/schemas.ts", `${batches.map((file,i)=>`import part${i} from "./${file}";`).join("\n")}\nexport const schemas: Record<string, unknown> = Object.assign({}, ${batches.map((_,i)=>`part${i}`).join(", ")});\n`);
for (const [name, schema] of schemas) {
  if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) throw new Error(`Unsupported type name: ${name}`);
  await output(`src/contracts/models/${name}.ts`, `// Generated from CoreService OpenAPI. Do not edit.\nimport type { Schemas } from "../models";\nexport type ${name} = ${typeOf(schema)};\n`);
}
await output("src/contracts/models.ts", `// Generated from CoreService OpenAPI. Do not edit.\nexport interface Schemas {\n${schemas.map(([name])=>`  ${name}: import("./models/${name}").${name};`).join("\n")}\n}\n`);
await output("src/contracts/operation-types.ts", `// Generated from CoreService OpenAPI. Do not edit.\nimport type { Schemas } from "./models";\nexport interface Operations {\n${operations.map(o=>{
  const success = Object.entries(o.responses).filter(([status])=>/^2/.test(status)).map(([,v])=>typeOf(v.content?.["application/json"]?.schema));
  return `  ${o.id}: { path: ${parameterType(o.parameters,"path")}; query: ${parameterType(o.parameters,"query")}; body: ${o.body?typeOf(o.body):"never"}; response: ${[...new Set(success)].join(" | ")||"unknown"} };`;
}).join("\n")}\n}\nexport type OperationId = keyof Operations;\n`);
const coverage = `# CoreService HTTP operation inventory\n\nGenerated from OpenAPI ${spec.info.version}; ${operations.length} operations, ${Object.keys(spec.paths).length} paths, ${schemas.length} models.\n\nThis inventory proves contract availability, not feature implementation or acceptance. See feature-coverage.md and tasks.md.\n\n| Operation | Method | Path | Group |\n|---|---|---|---|\n${operations.map(o=>`| ${o.id} | ${o.method} | \`${o.path}\` | ${o.group} |`).join("\n")}\n`;
await output("docs/api-coverage.md", coverage);
const docsRoot = resolve(root, "../CoreService/docs");
const index = await readFile(resolve(docsRoot,"README.md"),"utf8");
const linked = [...new Set([...index.matchAll(/\]\(([^)#]+\.md)(?:#[^)]*)?\)/g)].map(match=>match[1]))];
const rows = [];
for (const file of linked) {
  const path = resolve(docsRoot,file);
  const content = (await readFile(path,"utf8")).replaceAll("\r\n", "\n");
  const title = content.match(/^#\s+(.+)$/m)?.[1] || file;
  const headings = [...content.matchAll(/^##\s+(.+)$/gm)].slice(0,5).map(m=>m[1]).join("; ").replaceAll("|","/");
  rows.push(`| [${title}](../../CoreService/docs/${file}) | ${headings} | ${digest(content).slice(0,12)} |`);
}
await output("docs/source-documents.md", `# CoreService source document inventory\n\nAll ${linked.length} Markdown documents linked by CoreService/docs/README.md were read to build this index. Hashes use LF-normalized text to identify the source baseline; exact request fields are generated from OpenAPI. Runtime constraints must also be checked against the service implementation.\n\n| Source | Main sections | SHA-256 prefix |\n|---|---|---|\n${rows.join("\n")}\n`);
if (changed.length) throw new Error(`Generated contract drift: ${changed.join(", ")}`);
console.log(`${check?"Verified":"Generated"} ${operations.length} operations, ${schemas.length} models, ${linked.length} linked documents (${relative(root,source)}).`);
