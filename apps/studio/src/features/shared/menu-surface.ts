import type {
  MenuConfiguration,
  MenuSize,
  MenuSurfaceInfo,
} from "../../../../../contracts/ipc/menus";
import { copyMenuStyles } from "./menu-styles";

export interface MenuSurface {
  readonly id: string;
  readonly window: Window;
  readonly container: HTMLElement;
  update(size: MenuSize, closeOnBlur?: boolean): Promise<MenuSurfaceInfo>;
  show(): Promise<void>;
  close(): void;
}
interface SurfaceOptions {
  closeOnBlur: boolean;
  focusable: boolean;
  signal: AbortSignal;
  onClosed(): void;
}
const surfaces = new WeakMap<Document, MenuSurface>();
const menuBridge = () =>
  typeof window === "undefined" ? undefined : window.zeekDesktop?.menus;
export const hasMenuSurfaces = () => !!menuBridge();

export async function openMenuSurface(
  anchor: HTMLElement,
  size: MenuSize,
  options: SurfaceOptions,
): Promise<MenuSurface> {
  const menus = menuBridge();
  if (!menus) throw new Error("Desktop menu surfaces are unavailable.");
  const id = crypto.randomUUID();
  const sourceId = surfaces.get(anchor.ownerDocument)?.id ?? null;
  let popup: Window | null = null;
  let popupDocument: Document | undefined;
  let observer: MutationObserver | undefined;
  let live = true;
  let closeOnBlur = options.closeOnBlur;
  const close = () => {
    if (!live) return;
    live = false;
    observer?.disconnect();
    unsubscribe();
    options.signal.removeEventListener("abort", close);
    if (popupDocument) surfaces.delete(popupDocument);
    void menus.close(id).catch(() => {});
  };
  const unsubscribe = menus.onClosed((closedId) => {
    if (closedId !== id || !live) return;
    close();
    options.onClosed();
  });
  const update = async (next: MenuSize, nextBlur = closeOnBlur) => {
    closeOnBlur = nextBlur;
    if (!live || options.signal.aborted || !anchor.isConnected)
      throw new DOMException("Menu closed.", "AbortError");
    const rect = anchor.getBoundingClientRect();
    const request: MenuConfiguration = {
      action: "configure",
      popupId: id,
      sourceId,
      anchor: {
        x: rect.x,
        y: rect.y,
        width: Math.max(1, rect.width),
        height: Math.max(1, rect.height),
      },
      size: next,
      closeOnBlur,
      focusable: options.focusable,
    };
    const info = await menus.configure(request);
    if (!live || options.signal.aborted) {
      void menus.close(id).catch(() => {});
      throw new DOMException("Menu closed.", "AbortError");
    }
    return info;
  };
  options.signal.addEventListener("abort", close, { once: true });
  try {
    const info = await update(size);
    // The host admits only this prepared same-origin shell, with no preload or Node access.
    popup = window.open(info.url, info.frameName);
    if (!popup) throw new Error("The desktop menu window could not open.");
    await loaded(popup, info.url, options.signal);
    if (!live || options.signal.aborted)
      throw new DOMException("Menu closed.", "AbortError");
    const target = popup.document;
    popupDocument = target;
    const source = anchor.ownerDocument;
    const syncAppearance = () => {
      for (const name of ["class", "style", "lang", "data-theme", "data-palette"])
        target.documentElement.setAttribute(
          name,
          source.documentElement.getAttribute(name) ?? "",
        );
      target.body.className = source.body.className;
    };
    syncAppearance();
    observer = new MutationObserver(syncAppearance);
    observer.observe(source.documentElement, { attributes: true });
    observer.observe(source.body, {
      attributes: true,
      attributeFilter: ["class"],
    });
    await copyMenuStyles(source, target, options.signal);
    if (!live || options.signal.aborted)
      throw new DOMException("Menu closed.", "AbortError");
    const container = target.getElementById("menu-root");
    if (!container)
      throw new Error("The desktop menu document is unavailable.");
    const surface: MenuSurface = {
      id,
      window: popup,
      container,
      update,
      show: () => menus.show(id),
      close,
    };
    surfaces.set(target, surface);
    return surface;
  } catch (error) {
    close();
    throw error;
  }
}

function loaded(popup: Window, url: string, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    let timer: ReturnType<typeof setTimeout>;
    const finish = (error?: Error) => {
      clearTimeout(timer);
      popup.removeEventListener("load", check);
      signal.removeEventListener("abort", abort);
      error ? reject(error) : resolve();
    };
    const check = () => {
      if (
        popup.location.href === url &&
        popup.document.readyState !== "loading"
      )
        finish();
    };
    const abort = () => finish(new DOMException("Menu closed.", "AbortError"));
    timer = setTimeout(
      () => finish(new Error("The desktop menu did not load.")),
      5000,
    );
    popup.addEventListener("load", check);
    signal.addEventListener("abort", abort, { once: true });
    check();
  });
}
