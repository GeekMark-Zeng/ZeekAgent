import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import operations from "./src/contracts/operations.json";

export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: {
    host: "localhost",
    port: 1420,
    strictPort: true,
    watch: {
      ignored: ["**/src-tauri/**", "**/.validation/**", "**/.sidecar-build/**"],
    },
  },
  envPrefix: ["VITE_", "TAURI_ENV_*"],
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
          if (id.includes("/highlight.js/")) return "syntax-highlighting";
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
