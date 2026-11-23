import {
  View,
  WebContentsView,
  session,
  type Session,
  type WebContents,
} from "electron";
import { randomUUID } from "node:crypto";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { basename, dirname, join, resolve, toNamespacedPath } from "node:path";
import type { StudioWindow } from "../main/window";
import { ControlledDownloads, denyDownload } from "./downloads";

export class BrowserPreparationError extends Error {}

function rejectRetiredRequest(
  _details: Electron.OnBeforeRequestListenerDetails,
  reply: (response: Electron.CallbackResponse) => void,
) {
  reply({ cancel: true });
}

const shieldUrl =
  "data:text/html,<html style='background:transparent'>" +
  "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none';style-src 'unsafe-inline'\"></html>";

// Electron keeps named sessions alive. Their permanent denial handlers must not capture a verification.
const denyPermission: NonNullable<Parameters<Session["setPermissionRequestHandler"]>[0]> =
  (_contents, _permission, reply) => reply(false);
const checkPermission = () => false;
const restrictShield: Parameters<Electron.WebRequest["onBeforeRequest"]>[0] = (details, reply) =>
  reply({ cancel: details.url !== shieldUrl });

export async function prepareVerificationSurface(
  window: StudioWindow,
  scratch: string,
  proxyRules: string,
  allows: (url: string) => boolean,
  signal: AbortSignal,
) {
  const root = resolve(scratch);
  const viewport = { width: 1280, height: 720 };
  let output: string | undefined;
  let context: Session | undefined;
  let view: WebContentsView | undefined;
  let shield: WebContentsView | undefined;
  let clip: View | undefined;
  let downloads: ControlledDownloads | undefined;
  let closed = false;
  const pages: WebContents[] = [];
  const cleanupErrors: unknown[] = [];

  function releaseNative(action: () => void) {
    try {
      action();
    } catch (error) {
      cleanupErrors.push(error);
    }
  }

  function closePage() {
    if (closed) return;
    closed = true;
    releaseNative(() =>
      context?.webRequest.onBeforeRequest(rejectRetiredRequest),
    );
    releaseNative(() => {
      if (
        clip &&
        !window.isDestroyed() &&
        window.contentView.children.includes(clip)
      ) {
        window.contentView.removeChildView(clip);
      }
    });
    for (const member of [shield, view])
      releaseNative(() => {
        if (member && clip?.children.includes(member))
          clip.removeChildView(member);
      });
    // A view may have lost its contents while loading. Retain each original handle independently.
    for (const page of pages)
      releaseNative(() => {
        if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
      });
  }

  async function dispose() {
    signal.removeEventListener("abort", closePage);
    for (const release of [
      closePage,
      () => downloads?.dispose(),
      () => context?.closeAllConnections(),
      () => context?.clearStorageData(),
      () => context?.clearCache(),
      () => {
        if (!output) return;
        if (dirname(output) !== root)
          throw new Error("Browser scratch ownership changed.");
        return rm(output, { recursive: true, force: true });
      },
    ]) {
      try {
        await release();
      } catch (error) {
        cleanupErrors.push(error);
      }
    }
    if (cleanupErrors.length)
      throw new AggregateError(
        cleanupErrors,
        "Browser cleanup was incomplete.",
      );
  }

  let stage =
    "Could not prepare browser verification files. Check space and access to the temporary directory.";
  signal.addEventListener("abort", closePage, { once: true });
  try {
    signal.throwIfAborted();
    await mkdir(root, { recursive: true });
    // Win32's ordinary temporary-directory API rejects even a 248-character result.
    const created = await mkdtemp(toNamespacedPath(join(root, "execution-")));
    output = join(root, basename(created));
    signal.throwIfAborted();
    stage = "Could not prepare the isolated browser verification page.";
    context = session.fromPartition("browser-" + randomUUID());
    await context.setProxy({
      mode: "fixed_servers",
      proxyRules,
      proxyBypassRules: "<-loopback>",
    });
    signal.throwIfAborted();
    context.setPermissionRequestHandler(denyPermission);
    context.setPermissionCheckHandler(checkPermission);
    context.on("will-download", denyDownload);
    context.webRequest.onBeforeRequest((details, reply) =>
      reply({ cancel: closed || !allows(details.url) }),
    );
    view = new WebContentsView({
      webPreferences: {
        session: context,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        nodeIntegrationInSubFrames: false,
        nodeIntegrationInWorker: false,
        webviewTag: false,
        webSecurity: true,
        allowRunningInsecureContent: false,
        backgroundThrottling: false,
        devTools: false,
      },
    });
    pages.push(view.webContents);
    view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
    view.webContents.setWebRTCIPHandlingPolicy("disable_non_proxied_udp");
    view.webContents.on("will-navigate", (event, url) => {
      if (closed || !allows(url)) event.preventDefault();
    });

    // Only the trusted transparent input shield uses this shared session.
    const shieldSession = session.fromPartition(
      "zeek-browser-input-shield-v1",
      { cache: false },
    );
    shieldSession.setPermissionRequestHandler(denyPermission);
    shieldSession.setPermissionCheckHandler(checkPermission);
    shieldSession.webRequest.onBeforeRequest(restrictShield);
    shield = new WebContentsView({
      webPreferences: {
        session: shieldSession,
        sandbox: true,
        nodeIntegration: false,
        contextIsolation: true,
        devTools: false,
      },
    });
    pages.push(shield.webContents);
    shield.setBackgroundColor("#00000000");
    await shield.webContents.loadURL(shieldUrl);
    signal.throwIfAborted();
    shield.webContents.on("before-input-event", (event) =>
      event.preventDefault(),
    );
    shield.webContents.on("before-mouse-event", (event) =>
      event.preventDefault(),
    );

    clip = new View();
    clip.setBorderRadius(8);
    clip.addChildView(view);
    clip.addChildView(shield);
    // The background page needs real frames for Chromium's action stability checks.
    window.contentView.addChildView(clip, 0);
    clip.setBounds({ x: 0, y: 0, ...viewport });
    view.setBounds({ x: 0, y: 0, ...viewport });
    shield.setVisible(false);
    downloads = new ControlledDownloads(context, view.webContents, output);
    context.removeListener("will-download", denyDownload);
    return {
      session: context,
      output,
      view,
      shield,
      clip,
      downloads,
      viewport,
      closePage,
      dispose,
    };
  } catch (error) {
    await dispose();
    throw new BrowserPreparationError(stage, { cause: error });
  }
}

export type VerificationSurface = Awaited<
  ReturnType<typeof prepareVerificationSurface>
>;
