import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { execFileSync } from "node:child_process";
const root = resolve(import.meta.dirname, "../..");
const lock = JSON.parse(await readFile(resolve(root, "package-lock.json"), "utf8"));
const sections = ["ZeekAgent Studio third-party notices", "Generated from the locked production dependencies. Electron, Rust, Microsoft eXecution Container and Node notices are included alongside the respective binaries."];
sections.push("Offline model metadata from https://models.dev", await readFile(
  resolve(root, "packages/client-core/providers/reference/LICENSE"), "utf8",
));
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
if (process.platform === "win32") {
  const metadata = JSON.parse(execFileSync("cargo", [
    "metadata", "--locked", "--format-version", "1", "--filter-platform", "x86_64-pc-windows-msvc",
    "--manifest-path", resolve(root, "apps/desktop/maintenance/Cargo.toml"),
  ], { encoding: "utf8", windowsHide: true, maxBuffer: 8 * 1024 * 1024 }));
  sections.push("Studio maintenance dependencies");
  for (const pkg of metadata.packages.filter(pkg => pkg.source)) {
    sections.push(`\n${pkg.name}@${pkg.version}\nLicense: ${pkg.license}`);
    const directory = dirname(pkg.manifest_path);
    for (const name of (await readdir(directory)).sort()) {
      if (/^(licen[sc]e|notice|copyright)/i.test(name))
        sections.push(await readFile(resolve(directory, name), "utf8"));
    }
  }
}
await mkdir(resolve(root, "desktop-resources"), { recursive: true });
await writeFile(resolve(root, "desktop-resources/THIRD_PARTY_NOTICES.txt"), sections.join("\n\n") + "\n");
console.log("Generated production dependency notices.");
