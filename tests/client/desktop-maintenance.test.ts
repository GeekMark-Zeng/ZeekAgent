// @vitest-environment node
import { EventEmitter } from "node:events";
import { resolve } from "node:path";
import { expect, it, vi } from "vitest";

it("hands off review after service shutdown but before destruction can end the Electron loop", async () => {
  const order: string[] = [];
  const app = Object.assign(new EventEmitter(), {
    isPackaged: false, getPath: () => resolve(".dev/studio-client/tmp"),
    setPath: vi.fn(), setName: vi.fn(), setAppUserModelId: vi.fn(),
    requestSingleInstanceLock: () => true, whenReady: async () => {},
    quit: () => app.emit("before-quit", { preventDefault() {} }), exit: vi.fn(), getVersion: () => "1",
  });
  const contents = Object.assign(new EventEmitter(), {
    session: { flushStorageData() {} }, loadURL: async () => {}, executeJavaScript: async () => {}, getZoomFactor: () => 1,
  });
  const window = Object.assign(new EventEmitter(), {
    studioContents: contents, getBounds() {}, getContentBounds() {}, contentView: { children: [] },
    isDestroyed: () => false, hide() {}, show() {}, destroy: () => { order.push("destroy"); },
  });
  let review!: () => Promise<void>;
  vi.doMock("electron", () => ({
    app, Menu: { setApplicationMenu() {} }, protocol: { registerSchemesAsPrivileged() {}, handle() {} },
    session: { defaultSession: {
      protocol: { handle() {} }, setPermissionCheckHandler() {}, setPermissionRequestHandler() {}, on() {},
    } },
  }));
  vi.doMock("../../apps/desktop/main/window", () => ({
    createStudioWindow: () => window, closeStudioContents: () => { order.push("flush"); },
  }));
  vi.doMock("../../apps/desktop/main/maintenance", () => ({
    prepareMaintenance: async () => async () => { await Promise.resolve(); order.push("handoff"); },
  }));
  vi.doMock("../../apps/desktop/service/manager", () => ({ ServiceManager: class { preconnect() {} } }));
  vi.doMock("../../apps/desktop/main/process-monitor", () => ({ startProcessMonitor: () => ({ shutdown() {} }) }));
  vi.doMock("../../apps/desktop/ipc/host", () => ({
    DesktopHost: class {
      install(callback: () => Promise<void>) { review = callback; }
      async shutdown() { order.push("shutdown"); }
    },
  }));
  vi.doMock("../../apps/desktop/main/diagnostics", () => ({
    DiagnosticLog: class {
      record() {}
      async flush() {}
      async measure(_: string, fn: () => unknown) { await fn(); }
    },
  }));
  await import("../../apps/desktop/main/index");
  await vi.waitFor(() => expect(review).toBeTypeOf("function"));
  await review();
  await vi.waitFor(() => expect(app.exit).toHaveBeenCalledWith(0));
  expect(order).toEqual(["shutdown", "flush", "handoff", "destroy"]);
});
