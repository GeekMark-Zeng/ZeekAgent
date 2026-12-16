import { spawn } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { resolve } from "node:path";
const studio = resolve(import.meta.dirname, "..");
const temporary = resolve(studio, "../.dev/studio-client/tmp/desktop-live");
await mkdir(temporary, { recursive: true });
const files = process.argv.slice(2);
const child = spawn(
  process.execPath,
  [
    "node_modules/vitest/vitest.mjs",
    "run",
    ...(files.length
      ? files
      : [
          "tests/desktop-development-live.test.ts",
          "tests/desktop-dock-menu-live.test.ts",
          "tests/desktop-diff-review-live.test.ts",
          "tests/desktop-draft-reading-live.test.ts",
          "tests/desktop-session-directory-live.test.ts",
          "tests/desktop-resource-drawer-live.test.ts",
          "tests/desktop-resource-form-live.test.ts",
          "tests/desktop-service-live.test.ts",
          "tests/desktop-monitor.test.ts",
          "tests/desktop-workflows-live.test.ts",
          "tests/desktop-workflow-viewport-live.test.ts",
          "tests/desktop-resources-live.test.ts",
        ]),
  ],
  {
    cwd: studio,
    stdio: "inherit",
    windowsHide: true,
    env: {
      ...process.env,
      STUDIO_LIVE_RUNTIME: "1",
      TEMP: temporary,
      TMP: temporary,
    },
  },
);
child.once("error", (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
child.once("exit", (code) => {
  process.exitCode = code ?? 1;
});
