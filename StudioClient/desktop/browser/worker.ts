import { app, BaseWindow, Menu, WebContentsView, type Rectangle } from "electron";
import { basename, isAbsolute, join } from "node:path";
import { connect } from "node:net";
import { once } from "node:events";
import type { BrowserVerificationIO, ClaimedVerification } from "./execution-channel";
import { NativeBrowserExecutions } from "./native-executions";
import { BrowserWorkerPipe } from "./worker-pipe";
import { BrowserWorkerPresentation } from "./worker-presentation";

export const browserWorkerSwitch = "--zeek-browser-worker";
export interface WorkerAdmission {
  id: string;
  claimed: ClaimedVerification;
  proxyRules: string;
}
export interface WorkerPlacement {
  bounds?: Rectangle;
  offset?: { x: number; y: number };
}

export async function startBrowserWorker(sdk: string) {
  const profile = app.commandLine.getSwitchValue("user-data-dir");
  const address = process.env.ZEEK_BROWSER_PIPE;
  const ticket = process.env.ZEEK_BROWSER_TICKET;
  delete process.env.ZEEK_BROWSER_PIPE;
  delete process.env.ZEEK_BROWSER_TICKET;
  const pipePrefix = "\\\\.\\pipe\\zeek-browser-";
  if (!address?.startsWith(pipePrefix) || !/^[a-f0-9]{48}$/.test(address.slice(pipePrefix.length)) ||
      !ticket || !/^[a-f0-9]{64}$/.test(ticket)) throw new Error("Missing private browser channel.");
  if (!isAbsolute(profile) || basename(profile) !== "profile") throw new Error("Missing private browser profile.");
  app.setPath("userData", profile);
  app.setPath("sessionData", profile);
  app.commandLine.appendSwitch("disable-backgrounding-occluded-windows");
  app.enableSandbox();
  const socket = connect(address);
  await once(socket, "connect");
  socket.write(Buffer.from(ticket, "hex"));
  await app.whenReady();
  Menu.setApplicationMenu(null);
  const window = new BaseWindow({
    title: "ZeekAgent verification", show: false, frame: false, thickFrame: false,
    hasShadow: false, roundedCorners: false, skipTaskbar: true, fullscreenable: false, focusable: false,
    width: 1280, height: 720, useContentSize: true, opacity: 0, backgroundColor: "#161d21",
  });
  const backdrop = new WebContentsView({
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, backgroundThrottling: false },
  });
  window.contentView.addChildView(backdrop);
  backdrop.setVisible(false);
  const fit = () => {
    const [width, height] = window.getContentSize();
    backdrop.setBounds({ x: 0, y: 0, width, height });
  };
  fit();
  window.on("resize", fit);
  const owner = Object.assign(window, { studioView: backdrop, studioContents: backdrop.webContents });
  const lifetime = new AbortController();
  let admission: WorkerAdmission | undefined;
  const presentation = new BrowserWorkerPresentation(window);
  const native = new NativeBrowserExecutions(owner, sdk, join(profile, "verification"), () => {
    const state = native.state();
    presentation.setManual(state.executions[0]?.control === "manual");
    pipe.notify("state", state);
  });
  const pipe = new BrowserWorkerPipe(socket, socket, async (method, value) => {
    if (method === "run") {
      if (admission) throw new Error("This browser process has already received its execution.");
      const run = value as WorkerAdmission;
      const original = run.claimed.owner;
      const serviceProbe = original.operation_id === "capability-probe" && original.session_id === "" &&
        original.run_id === "" && !run.claimed.scenario.service;
      if (!/^[a-f0-9]{48}$/.test(run.id) || (!serviceProbe && (!original.session_id || !original.run_id)))
        throw new Error("Missing browser execution owner.");
      admission = run;
      const io: BrowserVerificationIO = {
        closePageAccess: () => {
          presentation.finishAction();
          const focused = presentation.hide();
          pipe.notify("page-closed", { focused });
        },
        resource: async path => Buffer.from(await pipe.call<string>("resource", path), "base64"),
        application: request => pipe.call("application", request),
        report: async (kind, payload) => {
          if (kind === "step" || kind === "fatal" || kind === "intervened") presentation.finishAction();
          const receipt = await pipe.call<Awaited<ReturnType<BrowserVerificationIO["report"]>>>(
            "report", { kind, payload },
          );
          if (kind === "intent") presentation.startAction();
          return receipt;
        },
      };
      await native.run(run.id, run.claimed, io, lifetime.signal, run.proxyRules);
      return;
    }
    if (!admission) throw new Error("No browser execution has been admitted.");
    const { id, claimed: { owner: { session_id: sessionId } } } = admission;
    if (method === "control") {
      native.control(sessionId, id, value === true);
      return;
    }
    if (method !== "display") throw new Error("Unsupported browser worker operation.");
    const { bounds, offset } = value as WorkerPlacement;
    if (!bounds) {
      const focused = presentation.hide();
      native.display(sessionId, id);
      return { focused };
    }
    window.setBounds(bounds, false);
    fit();
    const [width, height] = window.getContentSize();
    native.display(sessionId, id, { x: 0, y: 0, width, height }, offset);
    presentation.show();
    return { focused: false };
  }, () => { throw new Error("Unexpected browser worker event."); }, () => {
    lifetime.abort();
    if (admission) native.cancel(admission.id);
    app.exit(0);
  });
  // The private supervisor verifies this hidden window's PID and assigns its actual Studio owner.
  process.stdout.write(`ZEEK_BROWSER_WINDOW ${window.getNativeWindowHandle().readBigUInt64LE()}\n`);
}
