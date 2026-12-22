// @vitest-environment node
import { EventEmitter } from "node:events";
import { resolve } from "node:path";
import { afterEach, expect, it, vi } from "vitest";

afterEach(() => {
  vi.useRealTimers();
  vi.doUnmock("node:process");
  vi.resetModules();
});

// Exercise the real single-instance and before-quit listeners, pausing the
// shutdown until all activation requests have arrived.
async function launch(packaged = true, failed = false, devServer?: string) {
  let finish!: () => void;
  const drain = new Promise<void>((done) => { finish = done; });
  const sent = vi.fn((_value, done) => done(null));
  const shell = Object.assign(new EventEmitter(), {
    env: { STUDIO_DEV_SERVER: devServer }, versions: process.versions, resourcesPath: resolve("desktop-resources"),
    channel: packaged ? undefined : {}, connected: !packaged, send: sent,
  });
  const app = Object.assign(new EventEmitter(), {
    isPackaged: packaged, getPath: () => resolve(".dev/studio-client/tmp"),
    setPath: vi.fn(), setName: vi.fn(), setAppUserModelId: vi.fn(),
    requestSingleInstanceLock: vi.fn((_data?: Record<string, unknown>) => true),
    whenReady: vi.fn(() => new Promise<void>(() => {})),
    quit: () => app.emit("before-quit", { preventDefault() {} }),
    exit: vi.fn(), relaunch: vi.fn(),
  });
  vi.doMock("electron", () => ({
    app, protocol: { registerSchemesAsPrivileged() {} },
  }));
  vi.doMock("../../apps/desktop/ipc/host", () => ({}));
  vi.doMock("../../apps/desktop/main/window", () => ({}));
  vi.doMock("../../apps/desktop/main/diagnostics", () => ({
    DiagnosticLog: class {
      record() {}
      flush() { return Promise.resolve(); }
      async measure() {
        await drain;
        if (failed) throw new Error("Failed to close.");
      }
    },
  }));
  vi.doMock("node:process", () => ({ default: shell }));
  await import("../../apps/desktop/main/index");
  const activate = (data = app.requestSingleInstanceLock.mock.calls[0]?.[0]) =>
    app.emit("second-instance", {}, ["not-studio", "--untrusted"], "outside", data);
  const complete = async () => {
    finish();
    await vi.waitFor(() => expect(app.exit).toHaveBeenCalledOnce());
  };
  return { app, sent, activate, complete, shell };
}

it("coalesces concurrent reopen requests after a clean exit without replaying incoming arguments", async () => {
  const { app, activate, complete } = await launch();
  app.quit();
  activate();
  activate();
  expect(app.relaunch).not.toHaveBeenCalled();
  await complete();
  expect(app.relaunch).toHaveBeenCalledExactlyOnceWith({ args: [] });
  expect(app.relaunch).toHaveBeenCalledBefore(app.exit);
  expect(app.exit).toHaveBeenCalledWith(0);
});

it("does not reopen on an untagged event or an earlier activation", async () => {
  const { app, activate, complete } = await launch();
  activate();
  app.quit();
  activate({ action: "not-studio" });
  await complete();
  expect(app.relaunch).not.toHaveBeenCalled();
});

it("does not reopen when shutdown could not settle the previous service", async () => {
  const { app, activate, complete } = await launch(true, true);
  app.quit();
  activate();
  await complete();
  expect(app.exit).toHaveBeenCalledWith(1);
  expect(app.relaunch).not.toHaveBeenCalled();
});

it("returns a single reopen request to the development launcher that owns Vite", async () => {
  const { app, sent, activate, complete } = await launch(false);
  app.quit();
  activate();
  await complete();
  expect(sent).toHaveBeenCalledExactlyOnceWith("studio:reopen", expect.any(Function));
  expect(app.relaunch).not.toHaveBeenCalled();
});

it("preserves manually started Vite without a launcher handshake", async () => {
  const { app, sent } = await launch(false, false, "1");
  expect(sent).not.toHaveBeenCalled();
  expect(app.whenReady).toHaveBeenCalledOnce();
});

it("does not let the process environment put the installed client in launcher mode", async () => {
  const { app, sent } = await launch(true, false, "launcher");
  expect(sent).not.toHaveBeenCalled();
  expect(app.whenReady).toHaveBeenCalledOnce();
});

it("requires the explicit ready response and accepts no address from the launcher", async () => {
  const { app, sent, shell } = await launch(false, false, "launcher");
  expect(sent).toHaveBeenCalledExactlyOnceWith("studio:vite", expect.any(Function));
  shell.emit("message", { endpoint: "http://localhost:1420/" });
  await vi.waitFor(() => expect(app.exit).toHaveBeenCalledWith(1));
  expect(app.whenReady).not.toHaveBeenCalled();
});

it("exits on a silent launcher without ever opening a renderer", async () => {
  vi.useFakeTimers();
  const { app, shell } = await launch(false, false, "launcher");
  await vi.advanceTimersByTimeAsync(30000);
  expect(app.exit).toHaveBeenCalledWith(1);
  expect(shell.listenerCount("message")).toBe(0);
  expect(app.whenReady).not.toHaveBeenCalled();
});

it("ignores late readiness when the launcher stops before boot", async () => {
  const { app, activate, complete, shell } = await launch(false, false, "launcher");
  shell.emit("disconnect");
  activate();
  shell.emit("message", "studio:vite-ready");
  await complete();
  expect(app.whenReady).not.toHaveBeenCalled();
  expect(app.relaunch).not.toHaveBeenCalled();
  expect(app.exit).toHaveBeenCalledWith(0);
});
