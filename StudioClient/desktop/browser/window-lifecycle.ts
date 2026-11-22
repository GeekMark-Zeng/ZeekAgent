import type { WebContentsView } from "electron";
import type { StudioWindow } from "../main/window";

export function onBrowserLayoutInvalidated(window: StudioWindow, hide: () => void) {
  window.on("resize", hide);
  window.studioContents.on("did-start-navigation", (_event, _url, sameDocument, mainFrame) => {
    if (mainFrame && !sameDocument) hide();
  });
  window.studioContents.on("render-process-gone", hide);
  window.studioContents.on("destroyed", hide);
}

export function returnBrowserFocus(window: StudioWindow, ...views: WebContentsView[]) {
  if (window.isDestroyed() || window.studioContents.isDestroyed() || !window.isFocused()) return;
  if (views.some(view => {
    const page = view.webContents;
    return page && !page.isDestroyed() && page.isFocused();
  })) window.studioContents.focus();
}
