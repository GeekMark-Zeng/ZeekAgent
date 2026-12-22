import { app, BaseWindow, Menu, screen, session, webContents, WebContentsView, type WebContents } from "electron";
import { existsSync, readFileSync } from "node:fs";
import { once } from "node:events";
import { readdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { monitorEventLoopDelay } from "node:perf_hooks";
import { queryObjects } from "node:v8";
import { BrowserHost } from "../../../apps/desktop/browser/host";
import { installedBrowserWorker, nativeBrowserWorker } from "../../../apps/desktop/browser/worker-process";
import { DiagnosticLog } from "../../../apps/desktop/main/diagnostics";
import { ownedPreviewCommands } from "./owned-preview-commands";
import { CoreClient } from "../../../apps/desktop/transport/http";

const [root, sdk] = process.argv.slice(2);
const secret = readFileSync(0, "ascii");
if (!/^[0-9a-f]{64}$/.test(secret)) throw new Error("Invalid private browser startup frame.");
const monitor = process.env.ZEEK_HYPER_SATURATION === "1" ? monitorEventLoopDelay({ resolution: 20 }) : null;
monitor?.enable();
app.setPath("userData", join(root, "profile"));

async function activateTestWindow(target: BaseWindow) {
  target.show();
  target.focus();
  const deadline = Date.now() + 1000;
  while (!target.isFocused() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 10));
  if (!target.isFocused()) throw new Error("Windows did not activate the requested test window.");
  await new Promise<void>(resolve => setImmediate(resolve));
}

async function receivedNativeFocus(page: WebContents) {
  const deadline = Date.now() + 500;
  while (!page.isFocused() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 10));
  return page.isFocused();
}

process.on("uncaughtException", async (error) => {
  await writeFile(join(root, "app-error.txt"), error.stack || String(error));
  app.exit(1);
});
void app
  .whenReady()
  .then(async () => {
    if (process.argv.includes("--isolated-pages")) Menu.setApplicationMenu(null);
    const window = new BaseWindow({
      width: 1000,
      height: 800,
      show: !process.argv.includes("--background-replay"),
    });
    const studio = new WebContentsView({
      webPreferences: { sandbox: true, nodeIntegration: false },
    });
    window.contentView.addChildView(studio);
    studio.setBounds({ x: 0, y: 0, width: 1000, height: 800 });
    await studio.webContents.loadURL(
      "data:text/html,<h1>Browser host integration</h1>",
    );
    const owner = Object.assign(window, {
      studioContents: studio.webContents,
      studioView: studio,
    });
    const bundled = resolve("desktop-resources/core-runtime");
    const worker = process.env.ZEEK_TEST_NATIVE_BROWSER
      ? nativeBrowserWorker(process.env.ZEEK_TEST_NATIVE_BROWSER)
      : process.argv.includes("--isolated-pages") ? {
      ...installedBrowserWorker(bundled), supervisor: __filename.replace(/\.cjs$/, ".supervisor.py"),
    } : undefined;
    const diagnostic = worker ? new DiagnosticLog(join(root, "worker-diagnostic.jsonl")) : undefined;
    const scratch = process.env.STUDIO_TEST_BROWSER_SCRATCH || join(root, "scratch");
    const host = new BrowserHost(owner as never, sdk, scratch, diagnostic, worker);
    if (process.argv.includes("--isolated-pages")) {
      await writeFile(join(root, "studio-window.json"), JSON.stringify({
        pid: process.pid, handle: Number(window.getNativeWindowHandle().readBigUInt64LE()),
        displayScale: screen.getDisplayMatching(window.getBounds()).scaleFactor,
      }));
    }
    let openedPages = 0;
    const observeResources = process.argv.includes("--observe-resources");
    class VerificationPageOwner {}
    if (observeResources) {
      let interrupted = false;
      app.on("web-contents-created", (_event, page) => {
        openedPages++;
        Object.defineProperty(page, Symbol("verification-page-owner"), { value: new VerificationPageOwner() });
        page.once("did-start-loading", () => {
          const closeController = existsSync(join(root, "interrupt-controller-startup")) &&
            page.session !== session.fromPartition("zeek-browser-input-shield-v1", { cache: false });
          if (!interrupted && (existsSync(join(root, "interrupt-first-load")) || closeController)) {
            interrupted = true;
            setImmediate(() => {
              if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
            });
          }
        });
      });
    }
    const port = JSON.parse(
      await readFile(join(root, "endpoint.json"), "utf8"),
    );
    await host.attach(new CoreClient(`http://127.0.0.1:${port}`), secret);
    if (process.env.ZEEK_TEST_NATIVE_BROWSER) {
      await writeFile(join(root, "browser-ready"), "");
    }
    let shown = false;
    let inspecting = false;
    let inspectionEnded = false;
    let ownershipChecked = false;
    let interruptedShield = false;
    let previousExecution = "";
    let retiredExecution = "";
    const previewCommand = worker && ownedPreviewCommands(root, owner, host);
    const ticker = setInterval(async () => {
      await previewCommand?.();
      const active = host.state().executions[0];
      if (active && active.id !== previousExecution) {
        retiredExecution = previousExecution;
        previousExecution = active.id;
      }
      if (active && !ownershipChecked) {
        ownershipChecked = true;
        let rejected = false;
        try {
          host.display("different-session", active.id, {
            x: 0,
            y: 0,
            width: 100,
            height: 100,
          });
        } catch {
          rejected = true;
        }
        if (!rejected) throw new Error("Cross-session preview was admitted.");
      }
      if (observeResources && active && !interruptedShield && existsSync(join(root, "interrupt-displayed-shield"))) {
        interruptedShield = true;
        const fault = JSON.parse(await readFile(join(root, "interrupt-displayed-shield"), "utf8"));
        if (active.session_id !== fault.session) throw new Error("Wrong workspace for shield fault.");
        host.display(active.session_id, active.id, { x: 10, y: 40, width: 640, height: 480 });
        const shieldSession = session.fromPartition("zeek-browser-input-shield-v1", { cache: false });
        const clip = window.contentView.children.at(-1);
        const shield = clip?.children.find((child): child is WebContentsView =>
          child instanceof WebContentsView && child.webContents.session === shieldSession);
        if (!shield?.getVisible()) throw new Error("The owned automatic preview has no visible input shield.");
        const contents = shield.webContents;
        const lost = once(contents, fault.kind === "crash" ? "render-process-gone" : "destroyed");
        if (fault.kind === "crash") contents.forcefullyCrashRenderer();
        else contents.close({ waitForBeforeUnload: false });
        await lost;
        await writeFile(join(root, "displayed-shield-lost"), active.id);
      }
      if (!worker && active?.step === "browser_evaluate" && !inspecting) {
        const [width, height] = window.getContentSize();
        host.display(active.session_id, active.id, {
          x: 10,
          y: 40,
          width: width - 20,
          height: height - 50,
        });
        if (!retiredExecution)
          throw new Error("No prior execution was observed.");
        // A late cleanup from an ended tab must not hide the current page.
        host.display(active.session_id, retiredExecution);
        host.control(active.session_id, active.id, false);
        inspecting = true;
      }
      if (!worker && active?.control === "manual" && !inspectionEnded) {
        inspectionEnded = true;
        if (process.argv.includes("--check-preview-lifecycle")) {
          const page = webContents.getAllWebContents().find(item => item.getURL() === active.url);
          const clip = window.contentView.children.find(member =>
            member.children.some(child => child instanceof WebContentsView && child.webContents === page));
          if (!page || !clip) throw new Error("The inspected workspace page was not found.");
          const bounds = clip.getBounds();
          const displayed = () =>
            window.contentView.children.indexOf(clip) > window.contentView.children.indexOf(studio);
          const original = page.id;
          await activateTestWindow(window);
          page.focus();
          const focused = await receivedNativeFocus(page);
          host.display(active.session_id, active.id);
          const hidden = !displayed();
          const returnedFocus = await receivedNativeFocus(studio.webContents) && !page.isFocused();
          host.display(active.session_id, active.id, bounds);
          const restored = displayed() && !page.isDestroyed() && page.id === original;
          page.focus();
          const otherWindow = new BaseWindow({ width: 360, height: 200, show: false });
          await activateTestWindow(otherWindow);
          host.display(active.session_id, active.id);
          const stayedInOtherWindow = otherWindow.isFocused();
          otherWindow.hide();
          await activateTestWindow(window);
          const returnedAfterActivation = await receivedNativeFocus(studio.webContents) && !page.isFocused();
          host.display(active.session_id, active.id, bounds);
          page.focus();
          await activateTestWindow(otherWindow);
          host.display(active.session_id, active.id);
          host.display(active.session_id, active.id, bounds);
          otherWindow.hide();
          await activateTestWindow(window);
          page.focus();
          await new Promise<void>(resolve => setImmediate(resolve));
          const keptRedisplayedPage = window.isFocused() && page.isFocused();
          otherWindow.destroy();
          const loaded = once(studio.webContents, "did-finish-load");
          studio.webContents.reload();
          await loaded;
          const hiddenOnReload = !displayed();
          studio.setBounds({ x: 13, y: 17, width: 800, height: 620 });
          studio.webContents.setZoomFactor(1.5);
          host.display(active.session_id, active.id, { x: 20, y: 24, width: 240, height: 160 }, { x: 60, y: 50 });
          const sourceView = clip.children.find(child => child instanceof WebContentsView && child.webContents === page);
          const shieldView = clip.children.find(child => child !== sourceView);
          const viewport = await page.executeJavaScript("({width: innerWidth, height: innerHeight})");
          const placement = {
            clip: clip.getBounds(), source: sourceView?.getBounds(), shield: shieldView?.getBounds(),
            originalViewport: viewport.width === active.viewport.width && viewport.height === active.viewport.height,
          };
          let outsideHidden = false;
          try {
            host.display(active.session_id, active.id, { x: 20, y: 350, width: 240, height: 160 });
          } catch {
            outsideHidden = !displayed();
          }
          const manual = host.state().executions.find(item => item.id === active.id)?.control === "manual";
          await writeFile(join(root, "manual-preview.json"), JSON.stringify({
            owner: { session: active.session_id, run: active.run_id, generation: active.generation },
            focused, hidden, returnedFocus, restored, hiddenOnReload, manual, pagePreserved: !page.isDestroyed(),
            stayedInOtherWindow, returnedAfterActivation, keptRedisplayedPage, placement, outsideHidden,
          }));
          host.display(active.session_id, active.id);
          studio.webContents.setZoomFactor(1);
          studio.setBounds({ x: 0, y: 0, width: 1000, height: 800 });
        }
        host.control(active.session_id, active.id, true);
      }
      if (!worker && active && !shown) {
        // The first scenario starts hidden; the second shows the very same owned page.
        const [width, height] = window.getContentSize();
        if (active.step === "browser_reload") {
          host.display(active.session_id, active.id, {
            x: 10,
            y: 40,
            width: width - 20,
            height: height - 50,
          });
          shown = true;
        }
      }
      const complete = await readFile(join(root, "result.json")).then(
        () => true,
        () => false,
      );
      const failed = await readFile(join(root, "error.txt")).then(
        () => true,
        () => false,
      );
      if (!complete && !failed) return;
      clearInterval(ticker);
      if (observeResources) {
        const extraPages = () => webContents.getAllWebContents().filter(page => page !== studio.webContents).length;
        // Closing a native contents may deliver its destroyed event on the next turn.
        const deadline = Date.now() + 1500;
        while (extraPages() && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 20));
        const state = host.state();
        // A terminal receipt may precede the release of the owned scratch directory.
        while ((await readdir(join(root, "scratch"))).length && Date.now() < deadline) {
          await new Promise(resolve => setTimeout(resolve, 20));
        }
        let retainedOwners = queryObjects(VerificationPageOwner);
        while (retainedOwners && Date.now() < deadline) {
          await new Promise(resolve => setTimeout(resolve, 40));
          retainedOwners = queryObjects(VerificationPageOwner);
        }
        await writeFile(join(root, "before-shutdown.json"), JSON.stringify({
          available: state.available, error: state.error, executions: state.executions.length,
          extraPages: extraPages(), openedPages, retainedOwners,
        }));
      }
      await host.shutdown();
      const remaining = host.state().executions.length;
      const studioAlive = !studio.webContents.isDestroyed();
      monitor?.disable();
      const cpu = monitor ? process.cpuUsage() : undefined;
      const metrics = monitor && cpu ? {
        samples: monitor.count,
        p95_ms: Math.max(0, monitor.percentile(95) / 1e6 - 20),
        p99_ms: Math.max(0, monitor.percentile(99) / 1e6 - 20),
        max_ms: Math.max(0, monitor.max / 1e6 - 20),
        cpu_seconds: (cpu.user + cpu.system) / 1e6,
        peak_rss_mib: process.resourceUsage().maxRSS / 1024,
        end_rss_mib: process.memoryUsage.rss() / 2**20,
      } : undefined;
      await writeFile(
        join(root, "cleanup.json"),
        JSON.stringify({ remaining, studioAlive, metrics }),
      );
      studio.webContents.close();
      window.destroy();
      app.exit(failed ? 1 : 0);
    }, 25);
  })
  .catch(async (error) => {
    await writeFile(join(root, "app-error.txt"), error.stack || String(error));
    app.exit(1);
  });
