import { spawn } from "node:child_process";
import { once } from "node:events";
import { join, resolve } from "node:path";
import electron from "electron";

const root = resolve(import.meta.dirname, "../..");
const built = process.argv.includes("--built");
const debug = process.argv.includes("--debug");
const { ELECTRON_RUN_AS_NODE, STUDIO_DEV_SERVER, ...environment } = process.env;

async function run(file, args) {
  const child = spawn(file, args, {
    cwd: root,
    stdio: "inherit",
    windowsHide: true,
  });
  const [code] = await once(child, "exit");
  if (code !== 0) throw new Error(`Desktop preparation failed (${code}).`);
}

let server;
let desktop;
let closing = false;
function close() {
  closing = true;
  // Electron owns the service supervisor and gracefully drains its clients
  // before exit. Never locate a process by name or stop an external service.
  if (desktop?.connected) desktop.disconnect();
}
for (const event of ["SIGINT", "SIGTERM", "disconnect"]) process.once(event, close);

async function start() {
  if (!built) {
    await run(process.execPath, ["tooling/packaging/prepare-sidecar.mjs"]);
    if (closing) return;
    await run(process.execPath, ["tooling/build/build-desktop.mjs", "--dev"]);
    if (closing) return;
    const { createServer } = await import("vite");
    server = await createServer({ configFile: join(root, "vite.config.ts") });
    if (closing) return;
    await server.listen();
    server.printUrls();
    environment.STUDIO_DEV_SERVER = "1";
  }
  if (closing) return;
  const args = debug
    ? ["--remote-debugging-address=127.0.0.1", "--remote-debugging-port=9222", root]
    : [root];
  // Windows applies the parent's first-show flag to the real Electron window.
  desktop = spawn(electron, args, {
    cwd: root,
    env: environment,
    stdio: ["inherit", "inherit", "inherit", "ipc"],
  });
  if (debug) console.log("Starting Studio renderer debugger on port 9222");
  const [code] = await once(desktop, "exit");
  process.exitCode = code ?? 1;
}

try {
  await start();
} finally {
  await server?.close();
  if (process.connected) process.disconnect();
}
