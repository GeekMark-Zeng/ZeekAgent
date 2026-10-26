import { BaseWindow, BrowserWindow, screen, type Rectangle } from "electron";
import type { StudioWindow } from "./window";
import {
  placeMenu,
  type MenuConfiguration,
  type MenuSurfaceInfo,
} from "../shared/menus";
import { failure } from "../transport/errors";

interface MenuEntry {
  request: MenuConfiguration;
  info: MenuSurfaceInfo;
  bounds: Rectangle;
  zoom: number;
  expiresAt: number;
  window?: BrowserWindow;
}

export class MenuWindows {
  private entries = new Map<string, MenuEntry>();
  private installed = false;
  constructor(
    private owner: StudioWindow,
    private development: boolean,
  ) {}

  install() {
    if (this.installed) return;
    this.installed = true;
    const contents = this.owner.studioContents;
    contents.setWindowOpenHandler((details) => {
      const id = details.frameName.replace(/^zeek-menu-/, "");
      const entry = this.entries.get(id);
      if (
        !entry ||
        entry.window ||
        entry.expiresAt < Date.now() ||
        details.url !== entry.info.url ||
        details.features ||
        details.frameName !== entry.info.frameName
      )
        return { action: "deny" };
      const parent = entry.request.sourceId
        ? this.entries.get(entry.request.sourceId)?.window
        : this.owner;
      if (!parent || parent.isDestroyed()) return { action: "deny" };
      return {
        action: "allow",
        outlivesOpener: false,
        overrideBrowserWindowOptions: {
          ...entry.bounds,
          parent,
          title: "ZeekAgent menu",
          show: false,
          frame: false,
          transparent: true,
          backgroundColor: "#00000000",
          hasShadow: false,
          resizable: false,
          movable: false,
          minimizable: false,
          maximizable: false,
          fullscreenable: false,
          skipTaskbar: true,
          focusable: entry.request.focusable,
          autoHideMenuBar: true,
          webPreferences: {
            preload: "",
            sandbox: true,
            contextIsolation: true,
            nodeIntegration: false,
            nodeIntegrationInSubFrames: false,
            webviewTag: false,
            webSecurity: true,
            allowRunningInsecureContent: false,
            spellcheck: false,
            devTools: this.development,
            zoomFactor: entry.zoom,
          },
        },
      };
    });
    contents.on("did-create-window", (window, details) => {
      const id = details.frameName.replace(/^zeek-menu-/, "");
      const entry = this.entries.get(id);
      if (!entry || details.url !== entry.info.url) return window.destroy();
      entry.window = window;
      window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
      window.webContents.on("will-navigate", (event, url) => {
        if (url !== entry.info.url) event.preventDefault();
      });
      window.webContents.on("will-frame-navigate", (event) => {
        if (!event.isMainFrame || event.url !== entry.info.url)
          event.preventDefault();
      });
      window.webContents.on("will-attach-webview", (event) =>
        event.preventDefault(),
      );
      window.on("blur", () => {
        if (!entry.request.closeOnBlur) return;
        setTimeout(() => {
          const focused = BaseWindow.getFocusedWindow();
          if (!this.containsWindow(id, focused)) this.close(id);
        }, 0);
      });
      window.on("closed", () => {
        if (this.entries.get(id) === entry) {
          this.entries.delete(id);
          this.closeDescendants(id);
          this.notifyClosed(id);
        }
      });
    });
    contents.on("did-start-navigation", () => this.closeAll());
    contents.on("render-process-gone", () => this.closeAll());
    const close = () => this.closeAll();
    this.owner.on("move", close);
    this.owner.on("resize", close);
    this.owner.on("minimize", close);
    this.owner.on("closed", close);
    this.owner.on("blur", () => {
      setTimeout(() => {
        const focused = BaseWindow.getFocusedWindow();
        for (const [id, entry] of this.entries)
          if (
            !entry.request.focusable &&
            entry.request.closeOnBlur &&
            focused !== this.owner &&
            !this.containsWindow(id, focused)
          )
            this.close(id);
      }, 0);
    });
  }

  configure(request: MenuConfiguration): MenuSurfaceInfo {
    for (const [id, entry] of this.entries)
      if (!entry.window && entry.expiresAt < Date.now()) this.close(id);
    const current = this.entries.get(request.popupId);
    if (current && current.request.sourceId !== request.sourceId)
      throw failure("invalid_menu_owner", "Menu ownership cannot change.");
    if (!current && this.entries.size >= 8)
      throw failure(
        "menu_surface_limit",
        "Close another menu before opening this one.",
      );
    const source = request.sourceId
      ? this.entries.get(request.sourceId)?.window
      : null;
    if (request.sourceId && (!source || source.isDestroyed()))
      throw failure(
        "invalid_menu_owner",
        "The menu anchor window is no longer available.",
      );
    const origin = source?.getContentBounds() ?? this.owner.getContentBounds();
    const view = source
      ? { x: 0, y: 0, width: origin.width, height: origin.height }
      : this.owner.studioView.getBounds();
    const zoom = (
      source?.webContents ?? this.owner.studioContents
    ).getZoomFactor();
    const anchor = {
      x: origin.x + view.x + request.anchor.x * zoom,
      y: origin.y + view.y + request.anchor.y * zoom,
      width: request.anchor.width * zoom,
      height: request.anchor.height * zoom,
    };
    if (
      anchor.x + anchor.width < origin.x + view.x ||
      anchor.y + anchor.height < origin.y + view.y ||
      anchor.x > origin.x + view.x + view.width ||
      anchor.y > origin.y + view.y + view.height
    )
      throw failure(
        "invalid_menu_anchor",
        "The menu anchor is outside its owner window.",
      );
    const area = screen.getDisplayMatching(anchor).workArea;
    const placement = placeMenu(
      anchor,
      { width: request.size.width * zoom, height: request.size.height * zoom },
      area,
      8 * zoom,
      8 * zoom,
    );
    const bounds = {
      x: Math.round(placement.x - 8 * zoom),
      y: Math.round(placement.y - 8 * zoom),
      width: Math.ceil(placement.width + 16 * zoom),
      height: Math.ceil(placement.height + 16 * zoom),
    };
    const base = this.development ? "http://localhost:1420" : "studio://app";
    const info: MenuSurfaceInfo = {
      popupId: request.popupId,
      url: `${base}/menu-shell.html?id=${request.popupId}`,
      frameName: `zeek-menu-${request.popupId}`,
      width: placement.width / zoom,
      height: placement.height / zoom,
    };
    const next = { request, info, bounds, zoom, expiresAt: Date.now() + 5000 };
    if (current) Object.assign(current, next);
    else this.entries.set(request.popupId, next);
    current?.window?.setBounds(bounds, false);
    return info;
  }

  show(id: string) {
    const entry = this.entries.get(id);
    if (!entry?.window || entry.window.isDestroyed())
      throw failure(
        "menu_surface_closed",
        "The menu window is no longer available.",
      );
    if (entry.window.isVisible()) return;
    if (entry.request.focusable) entry.window.show();
    else entry.window.showInactive();
  }
  close(id: string) {
    const entry = this.entries.get(id);
    if (!entry) return;
    this.entries.delete(id);
    this.closeDescendants(id);
    if (entry.window && !entry.window.isDestroyed()) entry.window.destroy();
    this.notifyClosed(id);
  }
  closeAll() {
    for (const id of [...this.entries.keys()]) this.close(id);
  }
  private closeDescendants(id: string) {
    for (const [childId, entry] of [...this.entries])
      if (entry.request.sourceId === id) this.close(childId);
  }
  private containsWindow(id: string, window: BaseWindow | null): boolean {
    const entry = this.entries.get(id);
    if (entry?.window === window) return true;
    return [...this.entries].some(
      ([childId, child]) =>
        child.request.sourceId === id && this.containsWindow(childId, window),
    );
  }
  private notifyClosed(id: string) {
    if (!this.owner.studioContents.isDestroyed())
      this.owner.studioContents.send("studio:menu-closed", id);
  }
}
