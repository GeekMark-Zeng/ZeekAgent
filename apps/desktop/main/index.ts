import { app, dialog, Menu, protocol, session } from "electron";
import { dirname, join, resolve } from "node:path";
import { mkdir } from "node:fs/promises";
import { startProcessMonitor } from "./process-monitor";
import { servicePaths } from "../service/paths";
import { ServiceManager } from "../service/manager";
import { DiagnosticLog } from "./diagnostics";
import { DesktopHost } from "../ipc/host";
import { trustedAppUrl } from "../ipc/validation";
import { serveResource, productionCsp } from "./resources";
import {
  closeStudioContents,
  createStudioWindow,
  type StudioWindow,
} from "./window";
import { reportStartupFailure } from "./startup-failure";

app.setName("ZeekAgent Studio");
app.setAppUserModelId("dev.zeekagent.studio");
protocol.registerSchemesAsPrivileged([
  {
    scheme: "studio",
    privileges: { standard: true, secure: true, supportFetchAPI: true },
  },
]);
const development = !app.isPackaged && process.env.STUDIO_DEV_SERVER === "1";
const debugpy = development ? process.env.STUDIO_DEBUGPY : undefined;
delete process.env.STUDIO_DEBUGPY;
const project = resolve(__dirname, "..");
const paths = servicePaths({
  localData: process.env.LOCALAPPDATA || app.getPath("appData"),
  config: app.getPath("appData"),
  resources: app.isPackaged
    ? process.resourcesPath
    : join(project, "desktop-resources"),
  packaged: app.isPackaged,
  profile: process.env.STUDIO_PROFILE_DIR,
});
app.setPath("userData", paths.userData);
app.setPath("sessionData", paths.userData);
const diagnostic = new DiagnosticLog(paths.diagnosticPath);
let window: StudioWindow | undefined;
let host: DesktopHost | undefined;
let service: ServiceManager | undefined;
let monitor: ReturnType<typeof startProcessMonitor> | undefined;
let quitting = false;
let quitReady = false;

if (!app.requestSingleInstanceLock()) app.quit();
else {
  if (!app.isPackaged && process.channel)
    process.once("disconnect", () => app.quit());
  app.on("second-instance", () => {
    if (quitting) return;
    if (window?.isMinimized()) window.restore();
    window?.show();
    window?.focus();
  });
  app.on("before-quit", (event) => {
    if (quitReady) return;
    event.preventDefault();
    if (quitting) return;
    quitting = true;
    const started = performance.now();
    diagnostic.record("desktop_exit_requested");
    if (window && !window.isDestroyed()) {
      window.hide();
      diagnostic.record("desktop_window_hidden", {
        elapsed_ms: Math.round((performance.now() - started) * 100) / 100,
      });
    }
    void (async () => {
      if (host) await host.shutdown();
      else await service?.shutdown();
      await diagnostic.measure("desktop_shutdown_monitor", () =>
        monitor?.shutdown(),
      );
      await diagnostic.measure("desktop_shutdown_storage", () =>
        window?.studioContents.session.flushStorageData(),
      );
      await diagnostic.measure(
        "desktop_shutdown_renderer",
        () => window && closeStudioContents(window),
      );
      diagnostic.record("desktop_shutdown_completed", {
        elapsed_ms: Math.round((performance.now() - started) * 100) / 100,
      });
      await diagnostic.flush();
      quitReady = true;
      if (window && !window.isDestroyed()) window.destroy();
      // Service shutdown and storage flush are complete. Do not wait on the
      // independent observer that is itself waiting for this process to exit.
      app.exit(0);
    })().catch(async (error) => {
      diagnostic.record("desktop_shutdown_failed", {
        category: error instanceof Error ? error.name : "UnknownError",
      });
      await diagnostic.flush();
      quitReady = true;
      app.exit(1);
    });
  });
  app.on("window-all-closed", () => app.quit());
  process.on("uncaughtException", (error) => {
    diagnostic.record("desktop_uncaught_exception", {
      category: error.name,
      stack: error.stack?.split("\n").slice(1).join("\n"),
    });
    app.quit();
  });
  process.on("unhandledRejection", (error) =>
    diagnostic.record("desktop_unhandled_rejection", {
      category: error instanceof Error ? error.name : "UnknownError",
    }),
  );
  void app
    .whenReady()
    .then(async () => {
      await mkdir(paths.userData, { recursive: true });
      diagnostic.record("desktop_start", {
        version: app.getVersion(),
        electron: process.versions.electron,
        chromium: process.versions.chrome,
        packaged: app.isPackaged,
      });
      monitor = startProcessMonitor(
        paths.runtime,
        paths.diagnosticPath + ".process.log",
        (event, fields) => diagnostic.record(event, fields),
      );
      await monitor.ready;
      if (quitting) return;
      service = new ServiceManager(paths, diagnostic, undefined, debugpy);
      service.preconnect();
      const browserSession = session.defaultSession;
      browserSession.protocol.handle("studio", (request) =>
        serveResource(join(project, "dist"), request),
      );
      browserSession.setPermissionCheckHandler(
        (contents, permission, origin, details) =>
          !!window &&
          contents === window.studioContents &&
          trustedAppUrl(origin, development) &&
          ["local-fonts", "clipboard-sanitized-write"].includes(permission) &&
          (!details.embeddingOrigin ||
            trustedAppUrl(details.embeddingOrigin, development)),
      );
      browserSession.setPermissionRequestHandler(
        (contents, permission, callback, details) =>
          callback(
            !!window &&
              contents === window.studioContents &&
              details.isMainFrame &&
              trustedAppUrl(details.requestingUrl, development) &&
              ["local-fonts", "clipboard-sanitized-write"].includes(permission),
          ),
      );
      browserSession.on("will-download", (event) => event.preventDefault());
      if (development)
        browserSession.webRequest.onHeadersReceived((details, callback) =>
          callback({
            responseHeaders: {
              ...details.responseHeaders,
              "Content-Security-Policy": [
                productionCsp
                  .replace(
                    "connect-src 'none'",
                    "connect-src 'self' ws://localhost:1420",
                  )
                  .replace(
                    "script-src 'self'",
                    "script-src 'self' 'unsafe-eval'",
                  ),
              ],
            },
          }),
        );
      Menu.setApplicationMenu(null);
      window = createStudioWindow(
        join(__dirname, "preload.cjs"),
        join(project, "apps/desktop/build-resources", "icon.ico"),
        development,
      );
      const main = window;
      main.studioContents.on("will-navigate", (event, url) => {
        if (!trustedAppUrl(url, development)) event.preventDefault();
      });
      main.studioContents.on("will-frame-navigate", (details) => {
        if (!details.isMainFrame || !trustedAppUrl(details.url, development))
          details.preventDefault();
      });
      main.studioContents.on("will-attach-webview", (event) =>
        event.preventDefault(),
      );
      let reloaded = false;
      main.studioContents.on("render-process-gone", (_event, details) => {
        diagnostic.record("renderer_process_failed", details);
        if (!quitting && !reloaded && details.reason !== "clean-exit") {
          reloaded = true;
          main.studioContents.reload();
        }
      });
      main.studioContents.on("unresponsive", () =>
        diagnostic.record("renderer_unresponsive"),
      );
      app.on("child-process-gone", (_event, details) =>
        diagnostic.record("child_process_failed", details),
      );
      host = new DesktopHost(
        main,
        service,
        diagnostic,
        development,
        process.env.STUDIO_STATE_IMPORT ||
          join(dirname(paths.userData), "client-state-transfer.json"),
      );
      host.install();
      main.on("close", (event) => {
        if (!quitReady) {
          event.preventDefault();
          app.quit();
        }
      });
      await main.studioContents.loadURL(
        development ? "http://localhost:1420" : "studio://app/",
      );
      await main.studioContents.executeJavaScript(
        "document.fonts.ready.then(() => null)",
      );
      if (quitting) return;
      main.show();
      diagnostic.record("window_ready", {
        bounds: main.getBounds(),
        content: main.getContentBounds(),
        views: main.contentView.children.map((view) => view.getBounds()),
        zoom: main.studioContents.getZoomFactor(),
      });
    })
    .catch((error) =>
      reportStartupFailure(
        error,
        diagnostic,
        () =>
          dialog.showErrorBox(
            "ZeekAgent Studio",
            "Unable to start the desktop client. Check the client log and rebuild or reinstall Studio.",
          ),
        () => app.quit(),
      ),
    );
}
