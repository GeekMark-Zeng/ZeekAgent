import { build } from "esbuild";
import { resolve } from "node:path";
const root = resolve(import.meta.dirname, "../..");
if (!process.argv.includes("--dev")) await import("./generate-notices.mjs");
await build({
  entryPoints: [resolve(root, "apps/desktop/main/entry.ts")],
  outfile: resolve(root, "dist-desktop/main.cjs"),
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
