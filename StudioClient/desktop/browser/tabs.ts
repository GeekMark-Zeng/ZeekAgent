import { session, WebContentsView, type Session } from "electron";
import { randomUUID } from "node:crypto";
import type { StudioWindow } from "../main/window";
import {
  browserAddress,
  BrowserNavigationPolicy,
  validateBrowserTabRequest,
  type BrowserTabId,
  type BrowserTabRequest,
  type BrowserTabsState,
  type BrowserTabState,
  type BrowserRectangle,
} from "./tab-contract";

interface Tab {
  view: WebContentsView;
  error: string;
  address: string;
}

// This host owns only user browsing. It has no SDK, service client or verification receipts.
export class BrowserTabs {
  private tabs = new Map<BrowserTabId, Tab>();
  private session: Session;
  private policy = new BrowserNavigationPolicy();
  private pending = false;
  private closing = false;
  constructor(private window: StudioWindow) {
    this.session = session.fromPartition(`user-browser-${randomUUID()}`, {
      cache: false,
    });
    this.session.setPermissionCheckHandler(() => false);
    this.session.setPermissionRequestHandler(
      (_contents, _permission, callback) => callback(false),
    );
    this.session.setDevicePermissionHandler(() => false);
    this.session.on("will-download", (event) => event.preventDefault());
    this.session.webRequest.onBeforeRequest((details, callback) => {
      callback({ cancel: !this.policy.permits(details.url, true) });
    });
    this.window.on("resize", () => this.hide());
    this.window.studioContents.on(
      "did-start-navigation",
      (_event, _url, sameDocument, mainFrame) => {
        if (mainFrame && !sameDocument) this.hide();
      },
    );
    this.window.studioContents.on("render-process-gone", () => this.hide());
    this.window.studioContents.on("destroyed", () => this.hide());
  }
  private hide() {
    for (const tab of this.tabs.values()) tab.view.setVisible(false);
  }
  protectService(endpoint: string) {
    this.policy.protectService(endpoint);
    for (const tab of this.tabs.values()) {
      const url = tab.view.webContents.getURL();
      if (url && !this.policy.permits(url)) {
        tab.view.webContents.stop();
        tab.error =
          "ZeekAgent service addresses cannot be opened in the browser.";
        void tab.view.webContents.loadURL("about:blank").catch(() => {});
      }
    }
    this.notify();
  }
  private notify() {
    if (this.pending || this.closing) return;
    this.pending = true;
    queueMicrotask(() => {
      this.pending = false;
      if (
        !this.closing &&
        !this.window.isDestroyed() &&
        !this.window.studioContents.isDestroyed()
      )
        this.window.studioContents.send("studio:browsing-state", this.state());
    });
  }
  state(): BrowserTabsState {
    const tabs: BrowserTabState[] = [];
    for (const [id, tab] of this.tabs) {
      const contents = tab.view.webContents;
      if (contents.isDestroyed()) continue;
      tabs.push({
        id,
        title: contents.getTitle().slice(0, 512),
        url: tab.address,
        loading: contents.isLoading(),
        canGoBack: contents.navigationHistory.canGoBack(),
        canGoForward: contents.navigationHistory.canGoForward(),
        error: tab.error,
      });
    }
    return { tabs };
  }
  private create(id: BrowserTabId) {
    if (this.closing) throw new Error("The browser is closing.");
    if (this.tabs.has(id)) return this.tabs.get(id)!;
    if (this.tabs.size >= 32)
      throw new Error("Close an unused browser tab before opening another.");
    const view = new WebContentsView({
      webPreferences: {
        session: this.session,
        sandbox: true,
        contextIsolation: true,
        nodeIntegration: false,
        nodeIntegrationInWorker: false,
        nodeIntegrationInSubFrames: false,
        webSecurity: true,
        allowRunningInsecureContent: false,
        webviewTag: false,
        devTools: false,
        navigateOnDragDrop: false,
        spellcheck: false,
      },
    });
    view.setBorderRadius(8);
    view.setVisible(false);
    this.window.contentView.addChildView(view);
    const tab: Tab = { view, error: "", address: "about:blank" };
    this.tabs.set(id, tab);
    const contents = view.webContents;
    contents.on("will-frame-navigate", (event) => {
      if (!this.policy.permits(event.url)) {
        event.preventDefault();
        if (event.isMainFrame) {
          tab.error = "This address is not allowed in the browser.";
          this.notify();
        }
      }
    });
    contents.on("will-redirect", (event, url) => {
      if (!this.policy.permits(url)) event.preventDefault();
    });
    contents.setWindowOpenHandler((details) => {
      if (
        !this.closing &&
        view.getVisible() &&
        this.policy.permits(details.url)
      ) {
        try {
          const next: BrowserTabId = `browser:${randomUUID()}`;
          this.navigate(next, details.url);
          this.window.studioContents.send("studio:browsing-opened", next);
        } catch {
          /* A rejected popup cannot create an unowned native window. */
        }
      }
      return { action: "deny" };
    });
    contents.on("will-attach-webview", (event) => event.preventDefault());
    contents.on("did-start-loading", () => {
      tab.error = "";
      this.notify();
    });
    contents.on("did-stop-loading", () => this.notify());
    contents.on("page-title-updated", () => this.notify());
    contents.on("did-navigate", (_event, url) => {
      tab.address = url;
      this.notify();
    });
    contents.on("did-navigate-in-page", (_event, url, mainFrame) => {
      if (mainFrame) {
        tab.address = url;
        this.notify();
      }
    });
    contents.on(
      "did-fail-load",
      (_event, code, description, _url, mainFrame) => {
        if (mainFrame && code !== -3) {
          tab.error = description;
          this.notify();
        }
      },
    );
    contents.on("render-process-gone", () => {
      tab.error = "The browser page stopped. Reload to try again.";
      this.notify();
    });
    void contents.loadURL("about:blank").catch(() => {});
    this.notify();
    return tab;
  }
  private navigate(id: BrowserTabId, input: string) {
    const url = browserAddress(input);
    if (!this.policy.permits(url))
      throw new Error("This address is not allowed in the browser.");
    const tab = this.create(id);
    tab.error = "";
    tab.address = url;
    // did-fail-load reports the current main-frame failure; stale aborted loads do not replace it.
    void tab.view.webContents.loadURL(url).catch(() => {});
    this.notify();
  }
  private display(id: BrowserTabId, rectangle?: BrowserRectangle) {
    const tab = this.tabs.get(id);
    if (!tab) return;
    if (rectangle) {
      const [width, height] = this.window.getContentSize();
      if (
        rectangle.x + rectangle.width > width ||
        rectangle.y + rectangle.height > height
      )
        throw new Error("Browser page exceeds its owning window.");
      tab.view.setBounds(rectangle);
      this.window.contentView.addChildView(tab.view);
    }
    tab.view.setVisible(!!rectangle);
    if (!rectangle && tab.view.webContents.isFocused())
      this.window.studioContents.focus();
  }
  private close(id: BrowserTabId) {
    const tab = this.tabs.get(id);
    if (!tab) return;
    this.tabs.delete(id);
    if (!this.window.isDestroyed())
      this.window.contentView.removeChildView(tab.view);
    if (!tab.view.webContents.isDestroyed())
      tab.view.webContents.close({ waitForBeforeUnload: false });
    this.notify();
  }
  request(input: BrowserTabRequest): BrowserTabsState {
    const request = validateBrowserTabRequest(input);
    if (request.action === "state") return this.state();
    const { id } = request;
    if (request.action === "create") this.create(id);
    else if (request.action === "close") this.close(id);
    else if (request.action === "navigate") this.navigate(id, request.url);
    else if (request.action === "display") this.display(id, request.rectangle);
    else {
      const contents = this.tabs.get(id)?.view.webContents;
      if (!contents || contents.isDestroyed())
        throw new Error("The browser tab is closed.");
      if (request.action === "back" && contents.navigationHistory.canGoBack())
        contents.navigationHistory.goBack();
      if (
        request.action === "forward" &&
        contents.navigationHistory.canGoForward()
      )
        contents.navigationHistory.goForward();
      if (request.action === "reload") contents.reload();
      if (request.action === "stop") contents.stop();
    }
    return this.state();
  }
  async shutdown() {
    this.closing = true;
    for (const id of this.tabs.keys()) this.close(id);
    await this.session.clearStorageData();
    await this.session.clearCache();
  }
}
