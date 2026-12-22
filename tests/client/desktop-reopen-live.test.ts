// @vitest-environment node
import { spawn } from "node:child_process";
import { once } from "node:events";
import { copyFile, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { build } from "esbuild";
import { expect, it } from "vitest";

async function buildEntry(root: string) {
  await build({
    entryPoints: [resolve("apps/desktop/main/entry.ts")],
    outfile: join(root, "dist-desktop/main.cjs"),
    bundle: true, platform: "node", format: "cjs", target: "node24", external: ["electron"],
  });
}

it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1")(
  "delivers a real second-instance request to one fresh Electron process after the first exits",
  async () => {
    const base = resolve(".dev/studio-client/tmp/reactivation");
    await mkdir(base, { recursive: true });
    const root = await mkdtemp(join(base, "launcher-"));
    const script = join(root, "tooling/development/start-desktop.mjs");
    await mkdir(dirname(script), { recursive: true });
    await copyFile(resolve("tooling/development/start-desktop.mjs"), script);
    await buildEntry(root);
    await writeFile(join(root, "package.json"), JSON.stringify({ name: "studio-reopen", main: "probe.cjs" }));
    const output = join(root, "events");
    // The process lock, quit event, main listeners, launcher IPC and child
    // lifetimes are real. Stop before starting the service or creating a UI.
    await writeFile(join(root, "probe.cjs"), `
const { app } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const events = ${JSON.stringify(output)};
const note = event => fs.appendFileSync(events, event + " " + process.pid + "\\n");
app.disableHardwareAcceleration();
app.whenReady = () => new Promise(() => {});
const safety = setTimeout(() => app.exit(7), 15000);
app.on("quit", () => clearTimeout(safety));
if (!process.argv.includes("--activate-again")) {
  app.once("second-instance", () => {
    // Start draining just before Studio's listener receives the same event.
    note("activation");
    app.quit();
  });
  app.once("ready", () => {
    if (fs.existsSync(events)) {
      note("reopened");
      app.quit();
      return;
    }
    note("original");
    spawn(process.execPath, [__dirname, "--activate-again"], {
      windowsHide: true, stdio: "ignore",
    });
  });
}
require("./dist-desktop/main.cjs");
`);
    const env = { ...process.env, STUDIO_PROFILE_DIR: join(root, "profile"), ZEEK_USER_HOME: join(root, "home") };
    Reflect.deleteProperty(env, "ELECTRON_RUN_AS_NODE");
    const child = spawn(process.execPath, [script, "--built"], {
      cwd: root, env, windowsHide: true, stdio: ["ignore", "pipe", "pipe", "ipc"],
    });
    const exited = once(child, "exit");
    const timeout = setTimeout(() => child.connected && child.disconnect(), 30000);
    let log = "";
    child.stdout?.on("data", (data) => { log += data; });
    child.stderr?.on("data", (data) => { log += data; });
    try {
      const [code] = await exited;
      expect(code, log).toBe(0);
      const events = (await readFile(output, "utf8")).trim().split(/\r?\n/).map((line) => line.split(" "));
      expect(events.map(([kind]) => kind), log).toEqual(["original", "activation", "reopened"]);
      expect(events[0][1]).toBe(events[1][1]);
      expect(events[2][1]).not.toBe(events[0][1]);
    } finally {
      clearTimeout(timeout);
      if (dirname(root) !== base) throw new Error("Unexpected activation fixture directory.");
      await rm(root, { recursive: true, force: true, maxRetries: 6, retryDelay: 200 });
    }
  },
  45000,
);

const development = it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1");

async function devLaunchers(blocker?: "occupied" | "different") {
  const base = resolve(".dev/studio-client/tmp/reactivation");
  await mkdir(base, { recursive: true });
  const root = await mkdtemp(join(base, "dev-"));
  const script = join(root, "tooling/development/start-desktop.mjs");
  const write = async (file: string, text: string) => {
    const path = join(root, file);
    await mkdir(dirname(path), { recursive: true });
    await writeFile(path, text);
  };
  await write("tooling/packaging/prepare-sidecar.mjs", "");
  await write("tooling/build/build-desktop.mjs", "");
  await mkdir(dirname(script), { recursive: true });
  await copyFile(resolve("tooling/development/start-desktop.mjs"), script);
  await write("package.json", JSON.stringify({ name: "studio-development", main: "probe.cjs" }));
  await buildEntry(root);

  // An exclusive file stands in for the fixed port across two independent
  // launchers. This fixture never probes or opens a real development port.
  await write("node_modules/vite/package.json", JSON.stringify({ type: "module", main: "index.mjs" }));
  await write("node_modules/vite/index.mjs", `
import { EventEmitter } from "node:events";
import { appendFileSync, writeFileSync } from "node:fs";
const note = event => appendFileSync("events", event + " " + process.pid + "\\n");
export function createServer() {
  const httpServer = Object.assign(new EventEmitter(), {
    listening: false,
    address: () => ({address: "127.0.0.1", port: process.env.STUDIO_PORT_TEST === "different" ? 1421 : 1420}),
  });
  return {
    httpServer, printUrls() {},
    async listen() {
      note("binding");
      writeFileSync("port", "owned", {flag: "wx"});
      httpServer.listening = true;
      note("bound");
    },
    async close() { note("closed"); httpServer.listening = false; httpServer.emit("close"); },
  };
}`);
  if (blocker === "occupied") await write("port", "unrelated");
  await write("probe.cjs", `
const { app } = require("electron");
const fs = require("node:fs");
const note = event => fs.appendFileSync("events", event + " " + process.pid + "\\n");
app.disableHardwareAcceleration();
// Never allow the monitor, service, navigation or real window to start.
app.whenReady = () => new Promise(() => {});
const safety = setTimeout(() => app.exit(7), 10000);
app.on("quit", () => clearTimeout(safety));
if (!process.env.STUDIO_SECOND_LAUNCHER) {
  const fresh = fs.existsSync("events") && fs.readFileSync("events", "utf8").includes("activation");
  app.once("second-instance", () => { note("activation"); app.quit(); });
  app.once("ready", () => note(fresh ? "reopened" : "original"));
  process.on("message", message => {
    if (message === "studio:vite-ready") {
      note("accepted");
      if (fresh) {
        if (app.isReady()) app.quit();
        else app.once("ready", () => app.quit());
      }
    }
  });
}
require("./dist-desktop/main.cjs");`);
  let log = "";
  const events = async () => (await readFile(join(root, "events"), "utf8").catch(() => ""))
    .trim().split(/\r?\n/).map((line) => line.split(" "));
  const running = new Set<ReturnType<typeof spawn>>();
  const launch = (second = false) => {
    const child = spawn(process.execPath, [script], {
      cwd: root, windowsHide: true, stdio: ["ignore", "pipe", "pipe", "ipc"],
      env: {
        ...process.env, ELECTRON_RUN_AS_NODE: "1", STUDIO_PROFILE_DIR: join(root, "profile"),
        ZEEK_USER_HOME: join(root, "home"), STUDIO_SECOND_LAUNCHER: second ? "1" : "", STUDIO_PORT_TEST: blocker,
      },
    });
    running.add(child);
    child.stdout?.on("data", data => { log += data; });
    child.stderr?.on("data", data => { log += data; });
    const timer = setTimeout(() => child.connected && child.disconnect(), 20000);
    return once(child, "exit").then(([code]) => code).finally(() => {
      clearTimeout(timer);
      running.delete(child);
    });
  };
  const cleanup = async () => {
    await Promise.all([...running].map(async child => {
      const stopped = once(child, "exit");
      if (child.connected) child.disconnect();
      await stopped;
    }));
    if (dirname(root) !== base) throw new Error("Unexpected development fixture directory.");
    await rm(root, { recursive: true, force: true, maxRetries: 6, retryDelay: 200 });
  };
  return { launch, cleanup, events, log: () => log };
}

development("lets a second development launcher activate Studio before competing for Vite", async () => {
  const probe = await devLaunchers();
  try {
    const original = probe.launch();
    await expect.poll(async () => (await probe.events()).map(([event]) => event),
      { interval: 50, timeout: 12000 }).toEqual(expect.arrayContaining(["original", "bound"]));
    expect(await probe.launch(true), probe.log()).toBe(0);
    expect(await original, probe.log()).toBe(0);
    const events = await probe.events();
    const pids = (kind: string) => events.filter(([event]) => event === kind).map(([, pid]) => pid);
    expect(pids("binding")).toHaveLength(1);
    expect(pids("closed")).toEqual(pids("binding"));
    expect(pids("activation")).toEqual(pids("original"));
    expect(pids("reopened")).toHaveLength(1);
    expect(pids("reopened")).not.toEqual(pids("original"));
    expect(pids("accepted")).toEqual([...pids("original"), ...pids("reopened")]);
  } finally {
    await probe.cleanup();
  }
}, 45000);

development.each(["occupied", "different"] as const)(
  "does not acknowledge a development server when the fixed port is %s",
  async blocker => {
    const probe = await devLaunchers(blocker);
    try {
      expect(await probe.launch(), probe.log()).toBe(1);
      const events = (await probe.events()).map(([event]) => event);
      expect(events).toContain("binding");
      expect(events).not.toContain("accepted");
      expect(events).not.toContain("reopened");
    } finally {
      await probe.cleanup();
    }
  },
  30000,
);
