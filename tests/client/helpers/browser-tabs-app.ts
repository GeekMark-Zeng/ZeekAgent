import { app, BaseWindow, WebContentsView } from "electron";
import { createServer } from "node:http";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { BrowserTabs } from "../../../apps/desktop/browser/tabs";

const [root] = process.argv.slice(2);
app.setPath("userData", join(root, "profile"));
const result: Record<string, unknown> = {};
const assert = (value: unknown, message: string) => {
  if (!value) throw new Error(message);
};
const waitFor = async (predicate: () => boolean) => {
  const deadline = Date.now() + 8000;
  while (!predicate()) {
    if (Date.now() > deadline)
      throw new Error("Browser state did not reach the expected boundary.");
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
};
void app.whenReady().then(async () => {
  let window: BaseWindow | undefined;
  let browsing: BrowserTabs | undefined;
  let blockedRequests = 0;
  let firstRequests = 0;
  const blocked = createServer((_request, response) => {
    blockedRequests++;
    response.end("Must not reach the service");
  });
  const pages = createServer((request, response) => {
    if (request.url === "/first") firstRequests++;
    response.setHeader("Content-Type", "text/html");
    response.end(`<title>${request.url === "/second" ? "Second page" : "First page"}</title>
      <a href="/second" target="_blank">New tab</a><p>Real browser page</p>`);
  });
  try {
    await new Promise<void>((resolve) => pages.listen(0, "127.0.0.1", resolve));
    await new Promise<void>((resolve) =>
      blocked.listen(0, "127.0.0.1", resolve),
    );
    const origin = `http://127.0.0.1:${(pages.address() as { port: number }).port}`;
    const service = `http://127.0.0.1:${(blocked.address() as { port: number }).port}`;
    window = new BaseWindow({ width: 1000, height: 800, show: false });
    const studio = new WebContentsView({
      webPreferences: { sandbox: true, nodeIntegration: false },
    });
    window.contentView.addChildView(studio);
    await studio.webContents.loadURL("data:text/html," + encodeURIComponent(
      '<h1>Owned Studio</h1><main style="position:absolute;left:24px;top:32px;width:320px;height:180px"></main>',
    ));
    const owner = Object.assign(window, {
      studioContents: studio.webContents,
      studioView: studio,
    });
    browsing = new BrowserTabs(owner as never);
    const host = browsing;
    host.protectService(service);
    host.request({ action: "navigate", id: "browser", url: origin + "/first" });
    await waitFor(
      () =>
        host.state().tabs[0]?.title === "First page" &&
        !host.state().tabs[0].loading,
    );
    const view = window.contentView.children.find(
      (child) => child !== studio,
    ) as WebContentsView;
    const contents = view.webContents;
    studio.setBounds({ x: 13, y: 17, width: 800, height: 620 });
    result.deviceScale = await studio.webContents.executeJavaScript("devicePixelRatio");
    const placements = [];
    for (const zoom of [1, 1.5, 0.75]) {
      studio.webContents.setZoomFactor(zoom);
      const panel = await studio.webContents.executeJavaScript(`(() => {
        const { x, y, width, height } = document.querySelector('main').getBoundingClientRect();
        return { x, y, width, height };
      })()`);
      host.request({ action: "display", id: "browser", rectangle: panel });
      placements.push(view.getBounds());
    }
    result.placements = placements;
    studio.webContents.setZoomFactor(1.5);
    let outsideRefused = false;
    try {
      host.request({ action: "display", id: "browser", rectangle: { x: 480, y: 32, width: 100, height: 180 } });
    } catch {
      outsideRefused = true;
    }
    result.outsideHidden = outsideRefused && !view.getVisible();
    studio.webContents.setZoomFactor(1);
    result.sandboxed = app
      .getAppMetrics()
      .find((metric) => metric.pid === contents.getOSProcessId())?.sandboxed;
    assert(result.sandboxed === true, "User page is not sandboxed.");
    result.node = await contents.executeJavaScript(
      "typeof process + ':' + typeof require + ':' + typeof zeekDesktop",
    );
    assert(
      result.node === "undefined:undefined:undefined",
      "User page received native privileges.",
    );
    assert(
      contents.session !== studio.webContents.session,
      "User browsing shares Studio storage.",
    );
    await contents.executeJavaScript("localStorage.userBrowsing='kept'");
    host.request({
      action: "navigate",
      id: "browser",
      url: origin + "/second",
    });
    await waitFor(
      () =>
        host.state().tabs[0].title === "Second page" &&
        !host.state().tabs[0].loading,
    );
    assert(host.state().tabs[0].canGoBack, "Back navigation is missing.");
    host.request({ action: "back", id: "browser" });
    await waitFor(
      () =>
        host.state().tabs[0].url.endsWith("/first") &&
        !host.state().tabs[0].loading,
    );
    assert(host.state().tabs[0].canGoForward, "Forward navigation is missing.");
    host.request({ action: "forward", id: "browser" });
    await waitFor(
      () =>
        host.state().tabs[0].url.endsWith("/second") &&
        !host.state().tabs[0].loading,
    );
    host.request({ action: "back", id: "browser" });
    await waitFor(
      () =>
        host.state().tabs[0].url.endsWith("/first") &&
        !host.state().tabs[0].loading,
    );
    const beforeReload = firstRequests;
    host.request({ action: "reload", id: "browser" });
    await waitFor(
      () => firstRequests > beforeReload && !host.state().tabs[0].loading,
    );
    assert(
      (await contents.executeJavaScript("localStorage.userBrowsing")) ===
        "kept",
      "Same-tab storage was lost.",
    );
    host.request({
      action: "display",
      id: "browser",
      rectangle: { x: 10, y: 40, width: 600, height: 500 },
    });
    assert(view.getVisible(), "Shown user page is not visible.");
    await contents.executeJavaScript(
      "window.open('/second', '_blank'); undefined",
    );
    await waitFor(
      () =>
        host.state().tabs.length === 2 &&
        host.state().tabs[1].title === "Second page",
    );
    result.tabs = host.state().tabs.length;
    const denied = await contents.executeJavaScript(
      `fetch(${JSON.stringify(service + "/api")}).then(()=>false,()=>true)`,
    );
    assert(
      denied && blockedRequests === 0,
      "Web page reached the protected service.",
    );
    let refused = false;
    try {
      host.request({
        action: "navigate",
        id: "browser",
        url: service + "/api",
      });
    } catch {
      refused = true;
    }
    assert(refused, "Address bar admitted the protected service.");
    await contents.executeJavaScript(
      "location.href='file:///C:/Windows/win.ini'; undefined",
    );
    await new Promise((resolve) => setTimeout(resolve, 100));
    assert(
      !contents.getURL().startsWith("file:"),
      "Page navigation escaped into host files.",
    );
    await studio.webContents.loadURL(
      "data:text/html,<h1>Recovered Studio</h1>",
    );
    assert(
      !view.getVisible(),
      "A browser page still overlays the reloading Studio renderer.",
    );
    host.request({
      action: "display",
      id: "browser",
      rectangle: { x: 10, y: 40, width: 600, height: 500 },
    });
    host.request({ action: "display", id: "browser" });
    assert(!view.getVisible(), "Hidden user page still overlays Studio.");
    const other = host.state().tabs[1].id;
    host.request({ action: "close", id: other });
    assert(host.state().tabs.length === 1, "Closing one tab removed another.");
    await host.shutdown();
    result.remaining = host.state().tabs.length;
    result.studioAlive = !studio.webContents.isDestroyed();
    result.blockedRequests = blockedRequests;
    assert(
      result.remaining === 0 && result.studioAlive,
      "Browser shutdown crossed ownership.",
    );
    studio.webContents.close();
  } catch (error) {
    result.error = error instanceof Error ? error.stack : String(error);
  } finally {
    await browsing?.shutdown();
    pages.closeAllConnections();
    blocked.closeAllConnections();
    pages.close();
    blocked.close();
    await writeFile(join(root, "result.json"), JSON.stringify(result, null, 2));
    window?.destroy();
    app.exit(result.error ? 1 : 0);
  }
});
