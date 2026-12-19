const { app } = require("electron");
const { monitorEventLoopDelay } = require("node:perf_hooks");
const { Session } = require("node:inspector");
const { writeFile } = require("node:fs/promises");
const { join } = require("node:path");
const http = require("node:http");

const root = process.env.STUDIO_MIXED_ROOT;
const loop = monitorEventLoopDelay({ resolution: 10 });
let target;
let phase = "startup";
const phases = [];
let sampling = false;
const samples = [];
const metricsCalls = [];
const requests = [];
const originalRequest = http.request;
http.request = function (...args) {
  const start = performance.now();
  const request = originalRequest.apply(this, args);
  const path = args[0] instanceof URL ? args[0].pathname : "";
  request.on("response", (response) =>
    response.once("end", () =>
      requests.push({
        path,
        status: response.statusCode,
        elapsed: performance.now() - start,
      }),
    ),
  );
  return request;
};
const originalMetrics = app.getAppMetrics.bind(app);
app.getAppMetrics = () => {
  const started = performance.now();
  const result = originalMetrics();
  metricsCalls.push({ at: Date.now(), duration: performance.now() - started });
  return result;
};
const profiler = new Session();
profiler.connect();
const profileCommand = (method) =>
  new Promise((resolve, reject) => {
    profiler.post(method, (error, result) =>
      error ? reject(error) : resolve(result),
    );
  });
const profiling = profileCommand("Profiler.enable").then(() =>
  profileCommand("Profiler.start"),
);
app.on("web-contents-created", (_event, contents) => {
  contents.on("did-finish-load", async () => {
    if (!contents.getURL().startsWith("studio://app/")) return;
    target = contents;
    await contents.executeJavaScript(`(() => {
      const data = { frames: [], interactions: [], longTasks: [], window: [], control: [], errors: [],
        started: performance.now() };
      let last = performance.now();
      function tick(now) { if (!document.hidden) data.frames.push(now-last); last=now; requestAnimationFrame(tick); }
      requestAnimationFrame(tick);
      const observer = new PerformanceObserver(list => {
        for (const item of list.getEntries()) data.longTasks.push({ start: item.startTime, duration: item.duration });
      });
      observer.observe({ type: 'longtask', buffered: true });
      for (const name of ['pointerdown','keydown','wheel']) addEventListener(name, event => {
        const start=performance.now();
        requestAnimationFrame(() => requestAnimationFrame(() => data.interactions.push({
          type:name, trusted:event.isTrusted, delay:performance.now()-start
        })));
      }, {passive:true});
      globalThis.__mixedLoad = data;
      data.browserPeak = 0;
      window.zeekDesktop.browser.onChanged(value => {
        data.browserPeak = Math.max(data.browserPeak, value.executions.length);
      });
      let probing = false;
      setInterval(async () => {
        if (probing) return;
        probing = true;
        const started = performance.now();
        try {
          await Promise.all([
            window.zeekDesktop.window.isMaximized().then(() => data.window.push(performance.now()-started)),
            window.zeekDesktop.serviceRequest({ request_id: crypto.randomUUID(), operation: 'getHealth',
              path: {}, query: {}, headers: {} }).then(result => {
                if (result.type === 'error') throw new Error(result.error.message);
                data.control.push(performance.now()-started);
              })
          ]);
        } catch (error) { data.errors.push(String(error)); }
        finally { probing = false; }
      }, 200);
    })()`);
    process.send?.({ type: "ready", pid: process.pid });
  });
});
const timer = setInterval(async () => {
  if (sampling || !target || target.isDestroyed()) return;
  sampling = true;
  try {
    const render = await target.executeJavaScript(`({
      heap: performance.memory?.usedJSHeapSize,
      nodes: document.getElementsByTagName('*').length,
      rows: document.querySelectorAll('.code-line').length,
      messages: document.querySelectorAll('.message').length
    })`);
    samples.push({
      at: Date.now(),
      phase,
      render,
      main: process.memoryUsage(),
      processes: app.getAppMetrics().map((p) => ({
        type: p.type,
        pid: p.pid,
        cpu: p.cpu.percentCPUUsage,
        memory: p.memory.workingSetSize,
        peak: p.memory.peakWorkingSetSize,
        sandboxed: p.sandboxed,
      })),
    });
  } catch {
  } finally {
    sampling = false;
  }
}, 1000);
function summary(values) {
  const sorted = [...values].sort((a, b) => a - b);
  return {
    count: sorted.length,
    p95: sorted[Math.floor(sorted.length * 0.95)] || 0,
    max: sorted.at(-1) || 0,
  };
}
async function save(label) {
  const renderer =
    target && !target.isDestroyed()
      ? await target.executeJavaScript(`(() => {
    const value=globalThis.__mixedLoad;
    return value ? {frames:value.frames,interactions:value.interactions,longTasks:value.longTasks,
      window:value.window,control:value.control,errors:value.errors,browserPeak:value.browserPeak,
      nodeAccess:typeof process+':'+typeof require} : {};
  })()`)
      : {};
  const data = {
    phase: label,
    eventLoop: { p95: loop.percentile(95) / 1e6, max: loop.max / 1e6 },
    metricsCalls: metricsCalls.splice(0),
    requests: requests.splice(0),
    browserPeak: renderer.browserPeak || 0,
    nodeAccess: renderer.nodeAccess,
    bridge: {
      window: summary(renderer.window || []),
      control: summary(renderer.control || []),
      errors: renderer.errors || [],
    },
    renderer: {
      frameGaps: summary(renderer.frames || []),
      interactions: renderer.interactions || [],
      longTasks: renderer.longTasks || [],
    },
    samples: samples.splice(0),
  };
  phases.push(data);
  await writeFile(
    join(root, "performance.json"),
    JSON.stringify(phases, null, 2),
  );
  loop.reset();
  await target?.executeJavaScript(
    "if(globalThis.__mixedLoad){for(const key of ['frames','interactions'," +
      "'longTasks','window','control','errors'])__mixedLoad[key]=[];}",
  );
}
process.on("message", async (value) => {
  if (value.action === "endpoint") {
    const result = await target.executeJavaScript(
      "window.zeekDesktop.configure(crypto.randomUUID(),null,null)",
    );
    process.send?.({ type: "connection", endpoint: result.endpoint });
  }
  if (value.action === "phase") {
    await save(phase);
    phase = value.name;
    process.send?.({ type: "phase", name: phase });
  }
  if (value.action === "finish") {
    await save(phase);
    clearInterval(timer);
    loop.disable();
    await profiling;
    const result = await profileCommand("Profiler.stop");
    await writeFile(
      join(root, "main.cpuprofile"),
      JSON.stringify(result.profile),
    );
    profiler.disconnect();
    app.quit();
  }
});
loop.enable();
require(process.env.STUDIO_MIXED_ENTRY);
