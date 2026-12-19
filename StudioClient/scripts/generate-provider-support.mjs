import { layout } from "../../tooling/layout.mjs";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const studio = resolve(import.meta.dirname, "..");
const core = resolve(layout().core, "src/data");
const catalog = JSON.parse(
  await readFile(resolve(core, "provider_integrations.json"), "utf8"),
);
const bundled = new Set(
  JSON.parse(
    await readFile(resolve(core, "bundled-provider-sdks.json"), "utf8"),
  ),
);
const hostRoutes = JSON.parse(
  await readFile(resolve(core, "core-sdk-routes.json"), "utf8"),
);
const support = Object.fromEntries(
  catalog.items.map((item) => [
    item.id,
    {
      protocols: item.supported_protocols,
      sdkPlatforms:
        item.implementation_status === "available" &&
        Object.hasOwn(hostRoutes, item.id)
          ? ["win32-amd64"]
          : [],
      runtimeOptional: Object.hasOwn(hostRoutes, item.id),
      sourceBuilds: [],
      bundled: bundled.has(item.id),
    },
  ]),
);
for (const file of (await readdir(resolve(core, "sdk-runtime-locks")))
  .filter((file) => file.endsWith(".json"))
  .sort()) {
  const plan = JSON.parse(
    await readFile(resolve(core, "sdk-runtime-locks", file), "utf8"),
  );
  const entry = support[plan.integration_id];
  if (!entry)
    throw new Error(
      `SDK lock has no catalog integration: ${plan.integration_id}`,
    );
  entry.sdkPlatforms = [
    ...new Set([
      ...entry.sdkPlatforms,
      `${plan.system}-${plan.machine.toLowerCase()}`,
    ]),
  ];
  entry.sourceBuilds = [
    ...new Set([...entry.sourceBuilds, ...(plan.source_builds || [])]),
  ];
}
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
console.log(
  `Provider support: ${catalog.items.length} catalog entries, ${Object.values(support).filter((item) => item.sdkPlatforms.length).length} locked SDK integrations.`,
);
