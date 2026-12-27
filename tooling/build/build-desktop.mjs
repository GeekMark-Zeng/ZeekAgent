import { build } from "esbuild";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
const root = resolve(import.meta.dirname, "../..");
function maintenanceDigest() {
  if (process.platform !== "win32") return "";
  const target = resolve(root, ".dev/studio-client/cache/maintenance");
  const platform = "x86_64-pc-windows-msvc";
  execFileSync("cargo", [
    "build", "--locked", "--release", "--target-dir", target,
    "--target", platform, "--config", `target.${platform}.rustflags=["-Ctarget-feature=+crt-static"]`,
    "--manifest-path", resolve(root, "apps/desktop/maintenance/Cargo.toml"),
  ], { cwd: root, windowsHide: true, stdio: "inherit" });
  const file = "studio-maintenance.exe";
  const binary = resolve(target, platform, "release", file);
  mkdirSync(resolve(root, "desktop-resources"), { recursive: true });
  copyFileSync(binary, resolve(root, "desktop-resources", file));
  return createHash("sha256").update(readFileSync(binary)).digest("hex");
}
if (!process.argv.includes("--dev")) await import("./generate-notices.mjs");
await build({
  entryPoints: [resolve(root, "apps/desktop/main/entry.ts")],
  outfile: resolve(root, "dist-desktop/main.cjs"),
  define: { STUDIO_MAINTENANCE_DIGEST: JSON.stringify(maintenanceDigest()) },
  bundle: true,
  platform: "node",
  format: "cjs",
  target: "node24",
  external: ["electron"],
  sourcemap: true,
});
await build({
  entryPoints: [resolve(root, "apps/desktop/preload/index.ts")],
  outfile: resolve(root, "dist-desktop/preload.cjs"),
  bundle: true,
  platform: "browser",
  format: "cjs",
  target: "es2022",
  external: ["electron"],
  sourcemap: true,
});
console.log("Built Electron main and sandboxed preload.");
