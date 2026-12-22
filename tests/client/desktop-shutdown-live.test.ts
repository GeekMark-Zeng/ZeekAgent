import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { expect, it } from "vitest";

it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1")(
  "hides on the close button immediately and keeps the service alive until its shutdown completes",
  async () => {
    const base = resolve(".dev/studio-client/tmp/shutdown-live");
    await mkdir(base, { recursive: true });
    const root = await mkdtemp(join(base, "probe-"));
    const profile = join(root, "profile");
    const diagnostic = join(profile, "logs/studio-dev.log");
    const observation = join(root, "observation.json");
    const entry = join(root, "probe.cjs");
    await writeFile(entry, `
const { app, BaseWindow } = require("electron");
const { readFileSync, writeFileSync } = require("node:fs");
const { performance } = require("node:perf_hooks");
const diagnostic = ${JSON.stringify(diagnostic)};
const output = ${JSON.stringify(observation)};
const result = {};
const save = () => writeFileSync(output, JSON.stringify(result));
let clicked = false;
let checking = false;
let began = 0;
let watchdog = setTimeout(() => { result.error = "Close test timed out."; save(); app.exit(2); }, 35000);
app.on("before-quit", () => {
  if (clicked && result.beforeQuitVisible === undefined) {
    const window = BaseWindow.getAllWindows()[0];
    result.beforeQuitVisible = window.isVisible();
    result.contentsAliveAtQuit = !window.studioContents.isDestroyed();
  }
});
require(${JSON.stringify(resolve("dist-desktop/main.cjs"))});
function observeShutdown() {
  if (!clicked || result.visibleWhileStopping !== undefined) return;
  const window = BaseWindow.getAllWindows()[0];
  result.visibleWhileStopping = window.isVisible();
  result.serviceStoppedAtQuit = readFileSync(diagnostic, "utf8").includes('"event":"service_stopped"');
  app.emit("second-instance", {}, [], "");
  result.visibleAfterSecondInstance = window.isVisible();
  save();
  setTimeout(() => app.quit(), 10);
}
const ready = setInterval(async () => {
  if (checking || clicked) return;
  checking = true;
  try {
    const window = BaseWindow.getAllWindows()[0];
    if (!window || !window.isVisible() || !readFileSync(diagnostic, "utf8").includes('"event":"service_ready"'))
      return;
    const state = await window.studioContents.executeJavaScript("window.zeekDesktop.browser.state()");
    result.paired = state.available;
    result.pairingError = state.error;
    if (!state.available) { save(); return; }
    clearInterval(ready);
    // The main entry imports the Studio host asynchronously. Observe its before-quit
    // handler in the same event turn, after it has registered and before clicking.
    app.once("before-quit", observeShutdown);
    window.once("hide", () => { result.hideMs = performance.now() - began; save(); });
    clicked = true;
    began = performance.now();
    void window.studioContents.executeJavaScript("document.querySelector('button.window-close').click()")
      .catch(error => { result.error = String(error); save(); });
  } catch {} finally { checking = false; }
}, 50);
app.on("quit", () => { clearTimeout(watchdog); clearInterval(ready); });
`);
    const environment: NodeJS.ProcessEnv = {
      ...process.env,
      STUDIO_PROFILE_DIR: profile,
      ZEEK_USER_HOME: join(root, "home"),
    };
    delete environment.ELECTRON_RUN_AS_NODE;
    delete environment.STUDIO_DEV_SERVER;
    const child = spawn(resolve("node_modules/electron/dist/electron.exe"), [entry], {
      cwd: process.cwd(),
      env: environment,
      stdio: ["ignore", "pipe", "pipe"],
    });
    const exited = once(child, "exit");
    let errors = "";
    child.stderr.on("data", (chunk) => { errors += chunk; });
    child.stdout.resume();
    const timeout = setTimeout(() => child.kill(), 45000);
    try {
      const [code] = await exited;
      expect(code, errors).toBe(0);
      const result = JSON.parse(await readFile(observation, "utf8"));
      expect(result.error).toBeUndefined();
      expect(result.paired, result.pairingError).toBe(true);
      expect(result.beforeQuitVisible).toBe(true);
      expect(result.contentsAliveAtQuit).toBe(true);
      expect(result.visibleWhileStopping, "The window should hide before cleanup awaits.").toBe(false);
      expect(result.visibleAfterSecondInstance, "A second launch must not reveal a closing window.").toBe(false);
      expect(result.serviceStoppedAtQuit).toBe(false);
      expect(result.hideMs).toBeLessThan(500);
      const events = (await readFile(diagnostic, "utf8")).trim().split("\n").map((line) => JSON.parse(line));
      expect(events.filter((event) => event.event === "desktop_exit_requested")).toHaveLength(1);
      expect(events.filter((event) => event.event === "service_stop_requested")).toHaveLength(1);
      expect(events.find((event) => event.event === "service_exit_observed")?.fields.code).toBe(0);
      expect(events.some((event) => event.event === "service_stopped")).toBe(true);
      expect(events.some((event) => event.event === "desktop_shutdown_failed")).toBe(false);
      const stages = events.filter((event) => event.event.startsWith("desktop_shutdown_"));
      expect(stages.map((event) => event.event)).toEqual([
        "desktop_shutdown_browser_tabs",
        "desktop_shutdown_browser_tasks",
        "desktop_shutdown_service",
        "desktop_shutdown_monitor",
        "desktop_shutdown_storage",
        "desktop_shutdown_renderer",
        "desktop_shutdown_completed",
      ]);
      for (const stage of stages) expect(stage.fields.elapsed_ms).toBeGreaterThanOrEqual(0);
      console.log("Close button visibility response:", result.hideMs.toFixed(1), "ms");
      console.log("Shutdown stages:", JSON.stringify(stages.map(({ event, fields }) => [event, fields.elapsed_ms])));
    } finally {
      clearTimeout(timeout);
      if (child.exitCode === null && child.signalCode === null) child.kill();
      await exited;
      if (dirname(root) !== base) throw new Error("Invalid shutdown test cleanup path.");
      await rm(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
    }
  },
  60000,
);
