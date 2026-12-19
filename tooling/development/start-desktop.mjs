import { spawn } from "node:child_process";
import { once } from "node:events";
import { access } from "node:fs/promises";
import { join, resolve } from "node:path";
import electron from "electron";

const root = resolve(import.meta.dirname, "../..");
const built = process.argv.includes("--built");
const debug = process.argv.includes("--debug");
const { ELECTRON_RUN_AS_NODE, STUDIO_DEV_SERVER, STUDIO_DEBUGPY, ...environment } = process.env;

async function run(file, args) {
  const child = spawn(file, args, {
    cwd: root,
    stdio: "inherit",
    windowsHide: true,
  });
  const [code] = await once(child, "exit");
  if (code !== 0) throw new Error(`Desktop preparation failed (${code}).`);
}

if (debug) {
  if (!STUDIO_DEBUGPY) throw new Error("Start the full-stack debugger from VS Code with Python Debugger installed.");
  await access(join(STUDIO_DEBUGPY, "__main__.py"));
  environment.STUDIO_DEBUGPY = STUDIO_DEBUGPY;
}
let server;
try {
  if (!built) {
    await run(process.execPath, ["tooling/packaging/prepare-sidecar.mjs"]);
    await run(process.execPath, ["tooling/build/build-desktop.mjs", "--dev"]);
    const { createServer } = await import("vite");
    server = await createServer({ configFile: join(root, "vite.config.ts") });
    await server.listen();
    server.printUrls();
    environment.STUDIO_DEV_SERVER = "1";
  }
  const args = debug ? ["--remote-debugging-port=9222", root] : [root];
  // Windows applies the parent's first-show flag to the real Electron window.
  const child = spawn(electron, args, {
    cwd: root,
    env: environment,
    stdio: ["inherit", "inherit", "inherit", "ipc"],
  });
  const exited = once(child, "exit");
  const close = () => {
    if (child.connected) child.disconnect();
  };
  process.once("SIGINT", close);
  process.once("SIGTERM", close);
  process.once("disconnect", close);
  if (debug) console.log("Starting Studio renderer debugger on port 9222");
  const [code] = await exited;
  process.exitCode = code ?? 1;
} finally {
  await server?.close();
}
