import { WebContentsView, type View } from "electron";
import type { StudioWindow } from "../main/window";

const awaitingActivation = new WeakSet<StudioWindow>();

function hasVisibleFocus(view: View): boolean {
  if (!view.getVisible()) return false;
  if (view instanceof WebContentsView) {
    const page = view.webContents;
    if (page && !page.isDestroyed() && page.isFocused()) return true;
  }
  return view.children.some(hasVisibleFocus);
}

function restoreOnActivation(window: StudioWindow) {
  if (awaitingActivation.has(window)) return;
  awaitingActivation.add(window);
  window.once("focus", () => {
    // Let Chromium finish restoring the last native view before checking the current layout.
    setImmediate(() => {
      awaitingActivation.delete(window);
      if (window.isDestroyed() || window.studioContents.isDestroyed()) return;
      if (!window.isFocused()) {
        restoreOnActivation(window);
        return;
      }
      if (window.studioContents.isFocused()) return;
      const layers = window.contentView.children;
      const studio = layers.indexOf(window.studioView);
      if (studio >= 0 && !layers.slice(studio + 1).some(hasVisibleFocus)) window.studioContents.focus();
    });
  });
}

export function onBrowserLayoutInvalidated(window: StudioWindow, hide: () => void) {
  window.on("resize", hide);
  window.studioContents.on("did-start-navigation", (_event, _url, sameDocument, mainFrame) => {
    if (mainFrame && !sameDocument) hide();
  });
  window.studioContents.on("render-process-gone", hide);
  window.studioContents.on("destroyed", hide);
}

export function returnBrowserFocus(window: StudioWindow, ...views: WebContentsView[]) {
  if (window.isDestroyed() || window.studioContents.isDestroyed()) return;
  if (!window.isFocused()) {
    restoreOnActivation(window);
    return;
  }
  if (views.some(view => {
    const page = view.webContents;
    return page && !page.isDestroyed() && page.isFocused();
  })) window.studioContents.focus();
}
