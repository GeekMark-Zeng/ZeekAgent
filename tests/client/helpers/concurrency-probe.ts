import { app, protocol } from "electron";
import { join } from "node:path";
import { writeFile } from "node:fs/promises";
import { monitorEventLoopDelay } from "node:perf_hooks";
import { DesktopHost } from "../../../apps/desktop/ipc/host";
import { createStudioWindow } from "../../../apps/desktop/main/window";
import { DiagnosticLog } from "../../../apps/desktop/main/diagnostics";
import type { ServiceManager } from "../../../apps/desktop/service/manager";

const root = process.env.LOAD_ROOT!;
const endpoint = process.env.LOAD_ENDPOINT!;
app.setPath("userData", join(root, "profile"));
protocol.registerSchemesAsPrivileged([
  {
    scheme: "studio",
    privileges: { standard: true, secure: true, supportFetchAPI: true },
  },
]);
async function run() {
  await app.whenReady();
  protocol.handle(
    "studio",
    () =>
      new Response(
        "<!doctype html><title>Concurrency acceptance</title><body>Load probe</body>",
        {
          headers: {
            "content-type": "text/html",
            "content-security-policy": "default-src 'self'",
          },
        },
      ),
  );
  const window = createStudioWindow(process.env.LOAD_PRELOAD!, "");
  const manager = {
    paths: { runtime: root, dataDir: root, userData: join(root, "profile") },
    connect: async () => ({
      endpoint,
      mode: "external",
      data_dir: null,
      log_path: null,
    }),
    browserPairingKey: () => null,
    shutdown: async () => {},
  } as unknown as ServiceManager;
  const host = new DesktopHost(
    window,
    manager,
    new DiagnosticLog(join(root, "host.log")),
    false,
    "",
  );
  host.install();
  const loop = monitorEventLoopDelay({ resolution: 10 });
  loop.enable();
  let peakRss = 0;
  let peakHeap = 0;
  const sampling = setInterval(() => {
    const memory = process.memoryUsage();
    peakRss = Math.max(peakRss, memory.rss);
    peakHeap = Math.max(peakHeap, memory.heapUsed);
  }, 50);
  try {
    await window.studioContents.loadURL("studio://app/");
    window.showInactive();
    const result = await window.studioContents.executeJavaScript(`(async () => {
    const stress = ${process.env.STUDIO_LOAD_STRESS === "1"};
    const bridge = window.zeekDesktop;
    const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
    const times = { control: [], window: [], events: [], reads: [] };
    const errors = [];
    const cursors = new Map();
    let ordered = true, received = 0, controlCount = 0;
    const invoke = async (operation, path = {}) => {
      const result = await bridge.serviceRequest({ request_id: crypto.randomUUID(), operation,
        path, query: {}, headers: operation === 'cancelRun' ? { 'If-Match': '"1"' } : {},
        ...(operation === 'cancelRun' ? { body: { expected_version: 1, expected_generation: 1 } } : {}) });
      if (result.type === 'error') throw new Error(result.error.code);
      return result.response.data;
    };
    await bridge.configure(crypto.randomUUID(), ${JSON.stringify(endpoint)}, 'external');
    const stops = [undefined, ...Array.from({ length: stress ? 10 : 5 }, (_, i) => 'run-' + i)].map(run_id => {
      const subscription_id = crypto.randomUUID();
      return bridge.subscribe({ subscription_id, ...(run_id ? { run_id } : { exclude_deltas: true }) }, event => {
        if (event.type === 'stream_state' && ['failed', 'reset_required'].includes(event.state))
          errors.push(event.error?.code || event.state);
        if (event.type !== 'stream_event') return;
        const n = Number(event.cursor);
        if (n <= (cursors.get(subscription_id) || 0)) ordered = false;
        if (run_id && n !== (cursors.get(subscription_id) || 0) + 1) ordered = false;
        cursors.set(subscription_id, n);
        received++;
        times.events.push(Date.now() - event.event.payload.sent);
      });
    });
    await sleep(1000);
    const ticker = setInterval(() => {
      const start = performance.now();
      void bridge.window.isMaximized().then(() => times.window.push(performance.now() - start));
      void invoke('cancelRun', { run_id: 'control' }).then(() => {
        times.control.push(performance.now() - start); controlCount++;
      }).catch(e => errors.push(e.message));
    }, 50);
    for (let wave = 0; wave < (stress ? 30 : 8); wave++) {
      await Promise.all(Array.from({ length: stress ? 128 : 64 }, async (_, i) => {
        const start = performance.now();
        try {
          const data = await invoke(i < 4 ? 'getRunSnapshot' : 'listSessions',
            i < 4 ? { run_id: 'large-' + i } : {});
          if (data.value.length !== (i < 4 ? (stress ? 8 : 2) * 1024 * 1024 : 16 * 1024))
            throw new Error('truncated');
        } catch (e) { errors.push(e.message); }
        times.reads.push(performance.now() - start);
      }));
      await sleep(100);
    }
    await sleep(2000);
    clearInterval(ticker);
    for (const stop of stops) stop();
    await sleep(100);
    const summarize = values => {
      values.sort((a,b) => a-b);
      return { count: values.length, p95: values[Math.floor(values.length * .95)] || 0,
        max: values.at(-1) || 0 };
    };
    return { times: Object.fromEntries(Object.entries(times).map(([k,v]) => [k,summarize(v)])),
      errors, ordered, received, streams: cursors.size, controlCount,
      nodeAccess: typeof process + ':' + typeof require };
  })()`);
    const transport = await (await fetch(endpoint + "/metrics")).json();
    await writeFile(
      join(root, "result.json"),
      JSON.stringify(
        {
          ...result,
          transport,
          loop: { p95: loop.percentile(95) / 1e6, max: loop.max / 1e6 },
          memory: { ...process.memoryUsage(), peakRss, peakHeap },
          electron: process.versions.electron,
        },
        null,
        2,
      ),
    );
  } catch (error) {
    await writeFile(
      join(root, "result.json"),
      JSON.stringify({ error: String(error) }),
    );
  } finally {
    clearInterval(sampling);
    loop.disable();
    await host.shutdown();
    window.destroy();
    app.exit(0);
  }
}
void run().catch(async (error) => {
  await writeFile(
    join(root, "result.json"),
    JSON.stringify({ error: String(error) }),
  );
  app.exit(1);
});
