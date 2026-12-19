import { defineConfig } from "vite";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import operations from "./packages/client-sdk/generated/operations.json" with { type: "json" };

const reactPlugins = react();
for (const plugin of reactPlugins) {
  const transform = plugin.transformIndexHtml;
  if (!transform) continue;
  const handler = typeof transform === "function" ? transform : transform.handler;
  // Let Vite externalize the refresh preamble before the desktop CSP applies.
  plugin.transformIndexHtml = { order: "pre", handler };
}

const validatorGroups = new Map(
  operations.map(({ id, group }) => [id, group.toLowerCase()]),
);

function chunkName(moduleId: string) {
  const id = moduleId.replaceAll("\\", "/");
  const validator = id.match(/\/client-sdk\/generated\/validators\/([^/]+)\.js$/)?.[1];
  if (validator) return `validate-${validatorGroups.get(validator) || "other"}`;
  if (
    id.includes("/client-sdk/generated/schemas-") ||
    id.endsWith("/client-sdk/generated/operations.json")
  )
    return "service-contract";
  if (id.includes("/@xyflow/") || id.includes("/d3-")) return "workflow-engine";
  if (id.includes("/dockview")) return "docking-engine";
  // Keep the full grammar registry lazy when a source file is first opened.
  if (id.includes("/highlight.js/")) return null;
  if (/\/node_modules\/(react|react-dom|scheduler)\//.test(id)) return "react-runtime";
  return id.includes("/node_modules/") ? "ui-vendor" : null;
}

export default defineConfig({
  root: resolve(import.meta.dirname, "apps/studio"),
  plugins: reactPlugins,
  clearScreen: false,
  server: {
    host: "localhost",
    port: 1420,
    strictPort: true,
    watch: {
      ignored: [
        "**/desktop/**",
        "**/dist-desktop/**",
        "**/desktop-resources/**",
      ],
    },
  },
  envPrefix: ["VITE_"],
  build: {
    outDir: "../../dist",
    emptyOutDir: true,
    target: "es2022",
    sourcemap: true,
    rolldownOptions: {
      output: {
        codeSplitting: {
          includeDependenciesRecursively: false,
          groups: [{ name: chunkName, debugName: "studio-modules" }],
        },
      },
    },
  },
});
