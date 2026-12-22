import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import { resolve } from "node:path";
const root = resolve(import.meta.dirname, "../..");
const lock = JSON.parse(await readFile(resolve(root, "package-lock.json"), "utf8"));
const sections = ["ZeekAgent Studio third-party notices", "Generated from the locked production dependencies. Electron, Rust, Microsoft eXecution Container and Node notices are included alongside the respective binaries."];
for (const [location, entry] of Object.entries(lock.packages).sort(([a], [b]) => a.localeCompare(b))) {
  if (!location.startsWith("node_modules/") || entry.link || entry.dev) continue;
  const directory = resolve(root, location);
  const packageInfo = JSON.parse(await readFile(resolve(directory, "package.json"), "utf8"));
  sections.push(`\n${packageInfo.name}@${packageInfo.version}\nLicense: ${JSON.stringify(packageInfo.license || entry.license || "See package notice")}`);
  const files = (await readdir(directory)).filter(name => /^(license|licence|copying|notice|ofl)(\.|$)/i.test(name));
  for (const file of files) {
    const content = await readFile(resolve(directory, file), "utf8").catch(() => "");
    if (content) sections.push(`${file}\n${content}`);
  }
}
await mkdir(resolve(root, "desktop-resources"), { recursive: true });
await writeFile(resolve(root, "desktop-resources/THIRD_PARTY_NOTICES.txt"), sections.join("\n\n") + "\n");
console.log("Generated production dependency notices.");
