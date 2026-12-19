import { EventEmitter } from "node:events";
import { randomUUID } from "node:crypto";
import { afterEach, expect, it, vi } from "vitest";
import type { StudioWindow } from "../../apps/desktop/main/window";
import type { MenuConfiguration } from "../../contracts/ipc/menus";
import { MenuWindows } from "../../apps/desktop/main/menus";

const desktop = vi.hoisted(() => ({
  focused: null as unknown,
  area: { x: 0, y: 0, width: 1920, height: 1040 },
}));
vi.mock("electron", () => ({
  BaseWindow: { getFocusedWindow: () => desktop.focused },
  screen: { getDisplayMatching: () => ({ workArea: desktop.area }) },
}));
class Contents extends EventEmitter {
  handler = (_details: Record<string, unknown>): any => ({ action: "deny" });
  send = vi.fn();
  zoom = 1;
  setWindowOpenHandler(handler: typeof this.handler) {
    this.handler = handler;
  }
  getZoomFactor() {
    return this.zoom;
  }
  isDestroyed() {
    return false;
  }
}
class Window extends EventEmitter {
  studioContents = new Contents();
  webContents = this.studioContents;
  studioView = { getBounds: () => ({ x: 0, y: 1, width: 600, height: 499 }) };
  bounds = { x: 100, y: 100, width: 600, height: 500 };
  destroyed = false;
  visible = false;
  show = vi.fn(() => {
    this.visible = true;
  });
  showInactive = vi.fn(() => {
    this.visible = true;
  });
  setBounds(bounds: typeof this.bounds) {
    this.bounds = bounds;
  }
  getContentBounds() {
    return this.bounds;
  }
  isDestroyed() {
    return this.destroyed;
  }
  isVisible() {
    return this.visible;
  }
  destroy() {
    this.destroyed = true;
    this.emit("closed");
  }
}
afterEach(() => {
  desktop.focused = null;
  vi.useRealTimers();
});
function setup() {
  const owner = new Window();
  const menus = new MenuWindows(owner as unknown as StudioWindow, false);
  menus.install();
  const request = (
    values: Partial<MenuConfiguration> = {},
  ): MenuConfiguration => ({
    action: "configure",
    popupId: randomUUID(),
    sourceId: null,
    anchor: { x: 580, y: 480, width: 20, height: 20 },
    size: { width: 260, height: 100 },
    closeOnBlur: true,
    focusable: true,
    ...values,
  });
  const open = (input: MenuConfiguration) => {
    const info = menus.configure(input);
    const details = { url: info.url, frameName: info.frameName, features: "" };
    const allowed = owner.studioContents.handler(details);
    const child = new Window();
    child.bounds = allowed.overrideBrowserWindowOptions;
    owner.studioContents.emit("did-create-window", child, details);
    return { info, child, allowed };
  };
  return { owner, menus, request, open };
}
it("admits only a prepared shell and keeps the native popup sandboxed without a preload", () => {
  const { owner, menus, request, open } = setup();
  const input = request();
  const info = menus.configure(input);
  for (const invalid of [
    { url: "https://example.com", frameName: info.frameName, features: "" },
    { url: info.url, frameName: "unowned", features: "" },
    {
      url: info.url,
      frameName: info.frameName,
      features: "nodeIntegration=yes",
    },
  ])
    expect(owner.studioContents.handler(invalid)).toEqual({ action: "deny" });
  const { child, allowed } = open(input);
  expect(
    allowed.overrideBrowserWindowOptions.webPreferences,
  ).not.toHaveProperty("preload");
  expect(allowed.overrideBrowserWindowOptions.webPreferences).toMatchObject({
    sandbox: true,
    contextIsolation: true,
    nodeIntegration: false,
    nodeIntegrationInSubFrames: false,
    webSecurity: true,
    webviewTag: false,
    allowRunningInsecureContent: false,
  });
  expect(allowed.overrideBrowserWindowOptions.parent).toBe(owner);
  expect(child.webContents.handler({ url: info.url })).toEqual({
    action: "deny",
  });
  const prevented = vi.fn();
  child.webContents.emit(
    "will-navigate",
    { preventDefault: prevented },
    "https://example.com",
  );
  expect(prevented).toHaveBeenCalledOnce();
  menus.closeAll();
});
it("places a popup beyond its owner bounds using the screen work area", () => {
  const { owner, menus, request, open } = setup();
  const { child } = open(request());
  expect(child.bounds).toMatchObject({
    x: 672,
    y: 601,
    width: 276,
    height: 116,
  });
  expect(child.bounds.x + child.bounds.width).toBeGreaterThan(
    owner.bounds.x + owner.bounds.width,
  );
  expect(child.bounds.y + child.bounds.height).toBeGreaterThan(
    owner.bounds.y + owner.bounds.height,
  );
  menus.closeAll();
});
it("converts web-view offsets and zoom to native display coordinates", () => {
  const { owner, menus, request, open } = setup();
  owner.studioContents.zoom = 1.25;
  const { child } = open(
    request({ anchor: { x: 200, y: 200, width: 20, height: 20 } }),
  );
  expect(child.bounds).toMatchObject({
    x: 340,
    y: 376,
    width: 345,
    height: 145,
  });
  menus.closeAll();
});
it("retains lifecycle ownership when a menu is resized after filtering", () => {
  const { owner, menus, request, open } = setup();
  const input = request();
  const { child } = open(input);
  menus.configure({ ...input, size: { width: 260, height: 60 } });
  child.destroy();
  expect(owner.studioContents.send).toHaveBeenCalledWith(
    "studio:menu-closed",
    input.popupId,
  );
  expect(() => menus.show(input.popupId)).toThrow("no longer available");
});
it("closes nested popups with their parent and rejects stale or changed ownership", () => {
  const { menus, request, open } = setup();
  const parent = request();
  const { child: parentWindow } = open(parent);
  const nested = request({
    sourceId: parent.popupId,
    anchor: { x: 8, y: 8, width: 20, height: 20 },
  });
  const { child: nestedWindow } = open(nested);
  expect(() => menus.configure({ ...nested, sourceId: null })).toThrow(
    "ownership",
  );
  menus.close(parent.popupId);
  expect(parentWindow.isDestroyed()).toBe(true);
  expect(nestedWindow.isDestroyed()).toBe(true);
  expect(() => menus.configure(request({ sourceId: parent.popupId }))).toThrow(
    "no longer available",
  );
});
it("keeps nonactivating input suggestions from stealing focus and closes on owner moves", () => {
  const { owner, menus, request, open } = setup();
  const input = request({ focusable: false });
  const { child } = open(input);
  menus.show(input.popupId);
  expect(child.showInactive).toHaveBeenCalledOnce();
  expect(child.show).not.toHaveBeenCalled();
  owner.emit("move");
  expect(child.isDestroyed()).toBe(true);
});
it("preserves a menu during an owned picker and dismisses it on an external blur", () => {
  vi.useFakeTimers();
  const { menus, request, open } = setup();
  const input = request({ closeOnBlur: false });
  const { child } = open(input);
  child.emit("blur");
  vi.runAllTimers();
  expect(child.isDestroyed()).toBe(false);
  menus.configure({ ...input, closeOnBlur: true });
  child.emit("blur");
  vi.runAllTimers();
  expect(child.isDestroyed()).toBe(true);
});
