// Test entry point for the unmodified production renderer, preload, service and Electron main bundle.
const { app, BaseWindow, screen } = require("electron");
const { checkPackagedStudio } = require("./check-packaged-studio.cjs");
const fs = require("node:fs/promises");
const { writeFileSync } = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { installMixedViews } = require("./hyperagent-mixed-views.cjs");

const studio = path.resolve(__dirname, "../../..");
const root = process.env.STUDIO_LOAD_ROOT;
const role = process.env.STUDIO_LOAD_ROLE;
const background = process.env.STUDIO_LOAD_BACKGROUND === "1";
const shipped = path.join(process.env.STUDIO_LOAD_RESOURCES, "app.asar");
if (!["board", "history"].includes(role) || !path.isAbsolute(root)) throw Error("Missing load-test profile");
const file = (name) => path.join(root, name + ".json");
const requestTotals = {};
const connection = Promise.withResolvers();
let opened;
if (background) {
  // Keep the user's foreground window untouched. Only the test-owned
  // Chromium surface receives trusted Electron input.
  BaseWindow.prototype.show = function () {
    this.setSkipTaskbar(true);
    this.setFocusable(false);
    this.setPosition(outsideDesktop(), 0, false);
    this.showInactive();
  };
}
function outsideDesktop() {
  return Math.min(...screen.getAllDisplays().map(({ bounds }) => bounds.x)) - 3000;
}
function observedWait(sample, requests) {
  const start = sample.clickStartMs;
  delete sample.clickStartMs;
  const end = start + sample.detailMs;
  let until = start;
  let wait = 0;
  let count = 0;
  for (const line of requests) {
    const from = Math.max(until, line.start);
    const to = Math.min(end, line.end ?? end);
    if (to > from) {
      wait += to - from;
      until = to;
    }
    if (to > start && line.start <= end) ++count;
  }
  return {
    ...sample,
    serviceWaitMs: wait,
    taskRequests: count,
    renderWaitMs: Math.max(0, sample.detailMs - sample.contentMs),
    otherMs: Math.max(0, sample.detailMs - wait),
  };
}
const messageReads = new Map();
const httpRequest = http.request;
http.request = function (...args) {
  const request = httpRequest.apply(this, args);
  if (!(args[0] instanceof URL)) return request;
  const route = args[0].pathname.replace(/\b[a-z]+_[0-9a-f]{32}\b/g, ":id");
  const start = performance.now();
  const records = opened;
  const timed = records && args[0].pathname.startsWith("/api/v1/hyperagent/tasks/" + records.id)
    ? { start: performance.timeOrigin + start } : null;
  if (timed) records.requests.push(timed);
  request.once("response", (response) =>
    response.once("end", () => {
      if (response.statusCode === 200 && route.startsWith("/api/v1/") && !route.includes("browser-")) {
        connection.resolve(args[0].origin);
      }
      if (timed) timed.end = performance.timeOrigin + performance.now();
      const total = (requestTotals[route] ??= { count: 0, ms: 0, maxMs: 0 });
      const elapsed = performance.now() - start;
      ++total.count;
      total.ms += elapsed;
      total.maxMs = Math.max(total.maxMs, elapsed);
      if (route === "/api/v1/messages/:id") {
        const reads = (messageReads.get(args[0].pathname) ?? 0) + 1;
        messageReads.set(args[0].pathname, reads);
        total.distinctMessages = messageReads.size;
        total.maxReadsPerMessage = Math.max(total.maxReadsPerMessage ?? 0, reads);
      }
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
async function run(contents) {
  const window = BaseWindow.getAllWindows().find((candidate) => candidate.studioContents === contents);
  if (!window) throw Error("Expected a Studio-owned window");
  const area = screen.getPrimaryDisplay().workArea;
  const width = Math.min(
    area.width,
    Math.max(role === "history" ? 1240 : 1040, Math.floor(area.width * 0.51)),
  );
  window.setBounds({
    x: background ? outsideDesktop() : area.x + (role === "history" ? 0 : area.width - width),
    y: area.y,
    width,
    height: Math.min(area.height, 1050),
  });
  if (background) {
    contents.setBackgroundThrottling(false);
    void signal(role + "-quit").then(() => app.quit());
  }
  window.setTitle("HyperAgent mixed load - " + role);
  // The renderer initiates its own connection. Issuing a second configure()
  // here would replace the in-flight transport and race the first read.
  const endpoint = await Promise.race([
    connection.promise,
    sleep(12000).then(() => {
      throw Error("Studio did not complete its first read");
    }),
  ]);
  await contents.executeJavaScript("(" + installMixedViews.toString() + ")()");
  const call = (method, ...args) =>
    contents.executeJavaScript("globalThis.hyperMixed." + method + "(..." + JSON.stringify(args) + ")");
  await mark(role + "-ready", {
    endpoint,
    window: window.getBounds(),
    refreshHz: screen.getPrimaryDisplay().displayFrequency,
    bundleFiles: await checkPackagedStudio(studio, shipped),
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
    await call("startTiming");
    await mark("board-loaded", { outcomes });
    await signal("measure");
    if (!background) window.focus();
    contents.focus();
    const samples = [];
    for (const outcome of [...outcomes, ...outcomes.slice(0, 4)]) {
      const { id, ...position } = await call("prepareClick", outcome);
      opened = { id, requests: [] };
      contents.sendInputEvent({ type: "mouseMove", ...position });
      contents.sendInputEvent({ type: "mouseDown", button: "left", clickCount: 1, ...position });
      contents.sendInputEvent({ type: "mouseUp", button: "left", clickCount: 1, ...position });
      samples.push(observedWait(await call("measured"), opened.requests));
      opened = undefined;
      await sleep(80);
    }
    await mark("board-measured", { samples });
    await signal("history-measured");
    await mark("clock", await call("readTiming"));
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
