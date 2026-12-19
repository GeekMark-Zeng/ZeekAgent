import type { StudioWindow } from "../main/window";
import type { BrowserRectangle } from "../../../contracts/ipc/tab-contract";

// A panel reports CSS pixels relative to Studio. Electron positions sibling views in window-local DIPs.
export function placeBrowserSurface(window: StudioWindow, rectangle: BrowserRectangle) {
  const view = window.studioView.getBounds();
  const zoom = window.studioContents.getZoomFactor();
  const [windowWidth, windowHeight] = window.getContentSize();
  const width = Math.min(view.width, windowWidth - view.x);
  const height = Math.min(view.height, windowHeight - view.y);
  const right = rectangle.x + rectangle.width;
  const bottom = rectangle.y + rectangle.height;
  if (right > Math.ceil(width / zoom) || bottom > Math.ceil(height / zoom)) return;

  // Round inward at fractional zoom. A CSS viewport can report its last partial pixel as a whole pixel.
  const left = Math.max(0, view.x + Math.ceil(rectangle.x * zoom));
  const top = Math.max(0, view.y + Math.ceil(rectangle.y * zoom));
  const bounds = {
    x: left,
    y: top,
    width: view.x + Math.min(width, Math.floor(right * zoom)) - left,
    height: view.y + Math.min(height, Math.floor(bottom * zoom)) - top,
  };
  if (bounds.width > 0 && bounds.height > 0) return { bounds, zoom };
}
