import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import operations from "./src/contracts/operations.json";

const reactPlugins = react();
for (const plugin of reactPlugins) {
  const transform = plugin.transformIndexHtml;
  if (!transform) continue;
  const handler =
    typeof transform === "function"
      ? transform
      : "handler" in transform
        ? transform.handler
        : transform.transform;
  // Let Vite externalize the refresh preamble before the desktop CSP applies.
  plugin.transformIndexHtml = { order: "pre", handler };
}

export default defineConfig({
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
    target: "es2022",
    sourcemap: true,
    rollupOptions: {
      output: {
        manualChunks(id) {
          const validator = id.match(
            /\/contracts\/validators\/([^/]+)\.js$/,
          )?.[1];
          if (validator)
            return `validate-${operations.find((operation) => operation.id === validator)?.group.toLowerCase() || "other"}`;
          if (
            id.includes("/contracts/schemas-") ||
            id.endsWith("/contracts/operations.json")
          )
            return "service-contract";
          if (id.includes("/@xyflow/") || id.includes("/d3-"))
            return "workflow-engine";
          if (id.includes("/dockview")) return "docking-engine";
          // Keep the full grammar registry lazy when a source file is first opened.
          if (id.includes("/highlight.js/")) return undefined;
          if (
            id.includes("/node_modules/react/") ||
            id.includes("/node_modules/react-dom/") ||
            id.includes("/node_modules/scheduler/")
          )
            return "react-runtime";
          if (id.includes("/node_modules/")) return "ui-vendor";
        },
      },
    },
  },
});
