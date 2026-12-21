import { bundledRuntime } from "../runtime/bundled";
import { spawn } from "node:child_process";
import { randomBytes, timingSafeEqual } from "node:crypto";
import { createServer, type Socket } from "node:net";
import { join } from "node:path";
import { app } from "electron";
import type { StudioWindow } from "../main/window";
import { BrowserWorkerPipe } from "./worker-pipe";

export interface BrowserWorkerRuntime {
  executable: string;
  flags: readonly string[];
  supervisor: string;
  developmentApp?: string;
  native?: true;
}

// Candidate builds select this entry from their trusted resource directory.
// No page, profile or service response can select the supervisor executable.
export function nativeBrowserWorker(directory: string): BrowserWorkerRuntime {
  const executable = join(directory, "zeekagent-browser-worker.exe");
  return {
    executable,
    flags: [],
    native: true,
    supervisor: executable,
    developmentApp: process.defaultApp ? __filename : undefined,
  };
}

export function installedBrowserWorker(runtime: string): BrowserWorkerRuntime {
  return {
    ...bundledRuntime(runtime).browser,
    developmentApp: process.defaultApp ? __filename : undefined,
  };
}

function workerEnvironment(): NodeJS.ProcessEnv {
  const allowed = [
    "SystemRoot", "WINDIR", "SystemDrive", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "ProgramData",
    "USERPROFILE", "USERNAME", "USERDOMAIN", "HOMEDRIVE", "HOMEPATH", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
  ];
  const env: NodeJS.ProcessEnv = {};
  for (const key of allowed) if (process.env[key]) env[key] = process.env[key];
  if (env.SystemRoot) env.Path = [join(env.SystemRoot, "System32"), env.SystemRoot].join(";");
  return env;
}

export async function launchBrowserWorker(
  runtime: BrowserWorkerRuntime, window: StudioWindow, profile: string,
  handle: (method: string, value: unknown) => Promise<unknown>,
  event: (name: string, value: unknown) => void,
  releasePage: () => void,
) {
  // A user-supplied display scale changes the screen coordinate system of this process.
  // Without an override, both processes follow Windows as the window moves between displays.
  const scale = Number(app.commandLine.getSwitchValue("force-device-scale-factor"));
  const args = [
    ...runtime.flags, ...(runtime.native ? [] : [runtime.supervisor]),
    "--owner", window.getNativeWindowHandle().readBigUInt64LE().toString(),
    "--profile", profile,
    ...(Number.isFinite(scale) && scale > 0 ? ["--device-scale-factor", String(scale)] : []),
    ...(runtime.developmentApp ? ["--development-app", runtime.developmentApp] : []),
  ];
  const path = "\\\\.\\pipe\\zeek-browser-" + randomBytes(24).toString("hex");
  const ticket = randomBytes(32);
  const sockets = new Set<Socket>();
  let pipe: BrowserWorkerPipe | undefined;
  let accept!: (pipe: BrowserWorkerPipe) => void;
  let reject!: (error: Error) => void;
  const ready = new Promise<BrowserWorkerPipe>((yes, no) => { accept = yes; reject = no; });
  let bound = false;
  const server = createServer(socket => {
    sockets.add(socket);
    socket.once("close", () => sockets.delete(socket));
    socket.on("error", () => socket.destroy());
    socket.setTimeout(1000, () => socket.destroy());
    const authenticate = () => {
      const proof: Buffer | null = socket.read(ticket.length);
      if (!proof) return;
      socket.removeListener("readable", authenticate);
      if (pipe || proof.length !== ticket.length || !timingSafeEqual(proof, ticket)) {
        socket.destroy();
        return;
      }
      socket.setTimeout(0);
      server.close();
      for (const other of sockets) if (other !== socket) other.destroy();
      pipe = new BrowserWorkerPipe(socket, socket, handle, event, error => {
        releasePage();
        reject(error);
        stop();
      });
      if (bound) accept(pipe);
    };
    socket.on("readable", authenticate);
  });
  await new Promise<void>((resolve, fail) => {
    server.once("error", fail);
    server.listen(path, () => { server.removeListener("error", fail); resolve(); });
  });
  const child = spawn(runtime.executable, args, {
    env: { ...workerEnvironment(), ZEEK_BROWSER_PIPE: path, ZEEK_BROWSER_TICKET: ticket.toString("hex") },
    stdio: ["ignore", "pipe", "pipe"], windowsHide: true,
  });
  let startup = "launching";
  child.stderr.on("data", bytes => {
    for (const line of bytes.toString("ascii").trim().split(/\r?\n/)) {
      if (/^BROWSER_STAGE [a-z-]+$/.test(line)) startup = line.slice(14);
      else if (/^BROWSER_FAILURE [A-Za-z]+ \d+$/.test(line)) startup += " " + line.slice(16);
    }
  });
  const closed = new Promise<void>(resolve => child.once("close", () => resolve()));
  const stop = () => {
    if (child.exitCode === null && child.signalCode === null && !child.killed) child.kill();
  };
  let handshake = "";
  child.stdout.on("data", bytes => {
    handshake += bytes.toString("ascii");
    if (handshake.length > 64 || bound) { stop(); return; }
    if (/^BOUND [1-9]\d*\r?\n$/.test(handshake)) {
      bound = true;
      if (pipe) accept(pipe);
    } else if (handshake.includes("\n")) stop();
  });
  const disconnected = (error = new Error("The verified browser process disconnected.")) => {
    if (server.listening) server.close();
    for (const socket of sockets) socket.destroy();
    pipe?.close(error);
    releasePage();
    reject(new Error(`Browser worker ${startup}: ${error.message}`));
    stop();
  };
  child.once("error", disconnected);
  child.once("close", () => disconnected());
  server.on("error", disconnected);
  const deadline = setTimeout(() => disconnected(new Error("The browser worker did not start in time.")), 8000);
  void ready.then(() => clearTimeout(deadline), () => clearTimeout(deadline));
  return { ready, closed, stop };
}

export type OwnedBrowserWorker = Awaited<ReturnType<typeof launchBrowserWorker>>;
