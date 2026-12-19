import Ajv2020 from "ajv/dist/2020.js";
import standalone from "ajv/dist/standalone/index.js";
import { readFile, writeFile, mkdir, readdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
const operations = JSON.parse(
  await readFile(resolve(root, "packages/client-sdk/generated/operations.json"), "utf8"),
);
const schemas = {};
for (const file of await readdir(resolve(root, "packages/client-sdk/generated")))
  if (/^schemas-\d+\.json$/.test(file))
    Object.assign(
      schemas,
      JSON.parse(await readFile(resolve(root, "packages/client-sdk/generated", file), "utf8")),
    );
const output = resolve(root, "packages/client-sdk/generated/validators");
await mkdir(output, { recursive: true });
const check = process.argv.includes("--check");
let count = 0;
const imports = [];
const entries = [];
async function save(path, content) {
  if (check) {
    const previous = await readFile(path, "utf8").catch(() => "");
    if (previous !== content) throw new Error(`Validator drift: ${path}`);
  } else await writeFile(path, content);
}
for (const operation of operations) {
  if (!operation.body || operation.content_type !== "application/json")
    continue;
  const ajv = new Ajv2020({
    strict: false,
    allErrors: true,
    validateFormats: false,
    code: { source: true, esm: true, lines: false },
  });
  const used = {};
  const visit = (value) => {
    if (!value || typeof value !== "object") return;
    if (
      typeof value.$ref === "string" &&
      value.$ref.startsWith("#/components/schemas/")
    ) {
      const name = value.$ref.split("/").at(-1);
      if (!Object.hasOwn(used, name)) {
        used[name] = schemas[name];
        visit(used[name]);
      }
    }
    for (const [key, nested] of Object.entries(value))
      if (!["example", "examples"].includes(key)) visit(nested);
  };
  visit(operation.body);
  const validate = ajv.compile({
    ...operation.body,
    components: { schemas: used },
  });
  let code = standalone(ajv, validate);
  const runtimeImports = [];
  code = code.replace(
    /require\("(ajv\/dist\/runtime\/[^\"]+)"\)\.default/g,
    (_, module) => {
      const name = `runtime${runtimeImports.length}`;
      runtimeImports.push(`import ${name} from "${module}.js";`);
      return `(${name}.default ?? ${name})`;
    },
  );
  code = runtimeImports.join("\n") + "\n" + code;
  await save(
    resolve(output, `${operation.id}.js`),
    `// Generated validation code. Compiled ahead of time for the production CSP.\n${code}\n`,
  );
  await save(
    resolve(output, `${operation.id}.d.ts`),
    `import type { ValidateFunction } from "ajv";\ndeclare const validate: ValidateFunction;\nexport default validate;\n`,
  );
  imports.push(
    `import ${operation.id} from "./validators/${operation.id}.js";`,
  );
  entries.push(operation.id);
  count++;
}
await save(
  resolve(root, "packages/client-sdk/generated/validators.ts"),
  `// Generated from CoreService request schemas. Do not edit.\nimport type { ValidateFunction } from "ajv";\n${imports.join("\n")}\nexport const validators: Record<string, ValidateFunction> = {${entries.join(",")}};\n`,
);
console.log(
  `${check ? "Verified" : "Generated"} ${count} CSP-compatible request validators.`,
);
