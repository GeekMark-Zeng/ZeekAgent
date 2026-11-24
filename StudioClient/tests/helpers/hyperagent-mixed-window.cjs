// Test entry point for the unmodified production renderer, preload, service and Electron main bundle.
const { app, BaseWindow, screen } = require("electron");
const fs = require("node:fs/promises");
const { writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { installMixedViews } = require("./hyperagent-mixed-views.cjs");

const studio = path.resolve(__dirname, "../..");
const root = process.env.STUDIO_LOAD_ROOT;
const role = process.env.STUDIO_LOAD_ROLE;
const shipped = path.join(process.env.STUDIO_LOAD_RESOURCES, "app.asar");
if (!["board", "history"].includes(role) || !path.isAbsolute(root)) throw Error("Missing load-test profile");
const file = (name) => path.join(root, name + ".json");
const requestTotals = {};
const httpRequest = http.request;
http.request = function (...args) {
  const request = httpRequest.apply(this, args);
  if (!(args[0] instanceof URL)) return request;
  const route = args[0].pathname.replace(/\b[a-z]+_[0-9a-f]{32}\b/g, ":id");
  const start = performance.now();
  request.once("response", (response) =>
    response.once("end", () => {
      const total = (requestTotals[route] ??= { count: 0, ms: 0, maxMs: 0 });
      const elapsed = performance.now() - start;
      ++total.count;
      total.ms += elapsed;
      total.maxMs = Math.max(total.maxMs, elapsed);
    }),
  );
  return request;
};
app.once("before-quit", () => writeFileSync(file(role + "-http"), JSON.stringify(requestTotals)));
const mark = async (name, value) => {
  const destination = file(name);
  const staging = destination + "." + process.pid;
  await fs.writeFile(staging, JSON.stringify(value));
  await fs.rename(staging, destination);
};
const exists = async (pathname) => {
  try {
    await fs.access(pathname);
    return true;
  } catch (error) {
    if (error.code === "ENOENT") return false;
    throw error;
  }
};
const signal = async (name) => {
  while (!(await exists(file(name)))) await sleep(40);
};
async function checkBundle() {
  const files = ["dist-desktop/main.cjs", "dist-desktop/preload.cjs"];
  async function collect(folder) {
    for (const entry of await fs.readdir(path.join(shipped, folder), { withFileTypes: true })) {
      const name = path.posix.join(folder, entry.name);
      if (entry.isDirectory()) await collect(name);
      else files.push(name);
    }
  }
  await collect("dist");
  for (const name of files) {
    const [built, packed] = await Promise.all([
      fs.readFile(path.join(studio, name)),
      fs.readFile(path.join(shipped, name)),
    ]);
    if (!built.equals(packed)) throw Error("Studio differs from the packaged application: " + name);
  }
  return files.length;
}
async function run(contents) {
  const window = BaseWindow.getAllWindows().find((candidate) => candidate.studioContents === contents);
  if (!window) throw Error("Expected a Studio-owned window");
  const area = screen.getPrimaryDisplay().workArea;
  const width = Math.min(
    area.width,
    Math.max(role === "history" ? 1240 : 1040, Math.floor(area.width * 0.51)),
  );
  window.setBounds({
    x: area.x + (role === "history" ? 0 : area.width - width),
    y: area.y,
    width,
    height: Math.min(area.height, 1050),
  });
  window.setTitle("HyperAgent mixed load - " + role);
  const bridge = await contents.executeJavaScript(
    "window.zeekDesktop.configure(crypto.randomUUID(),null,null)",
  );
  await contents.executeJavaScript("(" + installMixedViews.toString() + ")()");
  const call = (method, ...args) =>
    contents.executeJavaScript("globalThis.hyperMixed." + method + "(..." + JSON.stringify(args) + ")");
  await mark(role + "-ready", {
    endpoint: bridge.endpoint,
    window: window.getBounds(),
    bundleFiles: await checkBundle(),
    sandbox: app.getAppMetrics().find((entry) => entry.pid === contents.getOSProcessId())?.sandboxed,
    rendererNode: await contents.executeJavaScript("[typeof process, typeof require]"),
    electron: process.versions.electron,
  });
  if (role === "history") {
    const facts = await call("openHistory");
    const boundaries = [await call("scrollHistory", true), await call("scrollHistory", false)];
    await mark("history-loaded", { ...facts, boundaries });
    await signal("measure");
    const scrolls = [];
    while (!(await exists(file("board-measured")))) {
      scrolls.push(await call("scrollHistory", scrolls.length % 2 === 0));
      await sleep(120);
    }
    await fs.writeFile(path.join(root, "large-diff.jpg"), (await contents.capturePage()).toJPEG(86));
    await mark("history-measured", { scrolls, final: await call("historyFacts") });
    await signal("switch");
    await mark("switched", await call("switchWorkspace"));
  } else {
    const outcomes = await call("openBoard");
    await mark("board-loaded", { outcomes });
    await signal("measure");
    window.focus();
    contents.focus();
    const samples = [];
    for (const outcome of [...outcomes, ...outcomes.slice(0, 4)]) {
      const position = await call("prepareClick", outcome);
      contents.sendInputEvent({ type: "mouseMove", ...position });
      contents.sendInputEvent({ type: "mouseDown", button: "left", clickCount: 1, ...position });
      contents.sendInputEvent({ type: "mouseUp", button: "left", clickCount: 1, ...position });
      samples.push(await call("measured"));
      await sleep(80);
    }
    await mark("board-measured", { samples });
    await fs.writeFile(path.join(root, "work-items.jpg"), (await contents.capturePage()).toJPEG(86));
  }
}
app.on("web-contents-created", (_event, contents) => {
  contents.on("did-finish-load", () => {
    if (!contents.getURL().startsWith("studio://app/")) return;
    void run(contents).catch(async (error) => {
      const diagnostic = await contents
        .executeJavaScript("globalThis.hyperMixed?.diagnostic()")
        .catch(() => null);
      await mark(role + "-failure", { error: String(error), diagnostic });
    });
  });
});
require(path.join(studio, "dist-desktop/main.cjs"));
