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

async function startRenderer(child) {
  try {
    if (!server) {
      const { createServer } = await import("vite");
      if (!child.connected) return;
      const created = await createServer({
        configFile: join(root, "vite.config.ts"),
        server: { host: "localhost", port: 1420, strictPort: true },
      });
      if (!child.connected) return await created.close();
      server = created;
      await server.listen();
      server.httpServer?.once("close", close);
      server.printUrls();
    }
    const address = server.httpServer?.address();
    if (!server.httpServer?.listening || address?.port !== 1420 || !["127.0.0.1", "::1"].includes(address.address))
      throw new Error("Studio requires its own Vite listener on localhost:1420.");
    if (child.connected) child.send("studio:vite-ready", error => {
      if (error && child.connected) child.disconnect();
    });
  } catch (error) {
    console.error(error);
    if (child.connected) child.send("studio:vite-failed", () => {});
  }
}

async function start() {
  if (!built) {
    await run(process.execPath, ["tooling/packaging/prepare-sidecar.mjs"]);
    if (closing) return;
    await run(process.execPath, ["tooling/build/build-desktop.mjs", "--dev"]);
    if (closing) return;
    environment.STUDIO_DEV_SERVER = "launcher";
  }
  if (closing) return;
  const args = debug
    ? ["--remote-debugging-address=127.0.0.1", "--remote-debugging-port=9222", root]
    : [root];
  while (!closing) {
    // Windows applies the parent's first-show flag to the real Electron window.
    const child = spawn(electron, args, {
      cwd: root,
      env: environment,
      stdio: ["inherit", "inherit", "inherit", "ipc"],
    });
    desktop = child;
    if (debug) console.log("Starting Studio renderer debugger on port 9222");
    let reopen = false;
    let maintenance;
    let requested = false;
    child.on("message", (message) => {
      if (!built && !closing && message === "studio:vite" && !requested) {
        requested = true;
        void startRenderer(child);
      }
      if (message === "studio:reopen") reopen = true;
      if (message === "studio:maintenance:en" || message === "studio:maintenance:zh-CN")
        maintenance = message.slice("studio:maintenance:".length);
    });
    const [code] = await once(child, "exit");
    process.exitCode = code ?? 1;
    if (code === 0 && !closing && maintenance) {
      const directory = join(root, "desktop-resources");
      const review = spawn(join(directory, "studio-maintenance.exe"), [
        "development", maintenance, String(child.pid),
      ], { cwd: directory, env: environment, stdio: "ignore" });
      const [result] = await once(review, "exit");
      process.exitCode = result ?? 1;
      break;
    }
    if (code !== 0 || !reopen) break;
  }
}

try {
  await start();
} finally {
  await server?.close();
  if (process.connected) process.disconnect();
}
