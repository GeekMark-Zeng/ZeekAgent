import { layout } from "../layout.mjs";
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const studio = resolve(import.meta.dirname, "../..");
const core = resolve(layout().resources, "providers");
const catalog = JSON.parse(
  await readFile(resolve(core, "provider_integrations.json"), "utf8"),
);
// These are declared protocol identities. Only the active native service
// and its paired executable can attest the current platform's capabilities.
const support = Object.fromEntries(
  catalog.items.map((item) => [
    item.id,
    { protocols: item.supported_protocols, catalogRevision: catalog.revision },
  ]),
);
if (Object.keys(support).length !== catalog.items.length || !catalog.revision)
  throw new Error("Invalid bundled provider catalog.");
const content = `{\n${Object.entries(support)
  .sort(([a], [b]) => a.localeCompare(b))
  .map(([id, value]) => `${JSON.stringify(id)}:${JSON.stringify(value)}`)
  .join(",\n")}\n}\n`;
for (const file of ["packages/client-sdk/generated/provider-support.json"]) {
  const path = resolve(studio, file);
  if (process.argv.includes("--check")) {
    if ((await readFile(path, "utf8").catch(() => "")) !== content)
      throw new Error(`Provider support drift: ${file}`);
  } else await writeFile(path, content);
}
console.log(`Provider support: ${catalog.items.length} entries in ${catalog.revision}.`);
