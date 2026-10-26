import { useEffect, type RefObject } from "react";
import { placeMenu } from "../../../desktop/shared/menus";
import {
  hasMenuSurfaces,
  openMenuSurface,
  type MenuSurface,
} from "../shared/menu-surface";

// Dockview owns its overflow rows and their actions. Move those same nodes into
// the shared surface while retaining its original dismissal lifecycle.
export function useOverflowMenuSurface(root: RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    let anchor: HTMLElement | null = null;
    let wrapper: HTMLElement | null = null;
    let surface: MenuSurface | undefined;
    let controller: AbortController | undefined;
    let frame = 0;
    const dismiss = () => {
      if (wrapper?.isConnected) {
        const event = new KeyboardEvent("keydown", {
          key: "Escape",
          bubbles: true,
          cancelable: true,
        });
        event.preventDefault();
        wrapper.dispatchEvent(event);
      }
    };
    const reset = () => {
      cancelAnimationFrame(frame);
      controller?.abort();
      surface?.close();
      surface = undefined;
      controller = undefined;
      wrapper = null;
    };
    const capture = (event: Event) => {
      const target = event.target as Element;
      anchor =
        target.closest<HTMLElement>(".dv-tabs-overflow-dropdown-root") ??
        anchor;
    };
    const observer = new MutationObserver(() => {
      if (wrapper && !wrapper.isConnected) reset();
      const menu = element.querySelector<HTMLElement>(
        ".dv-tabs-overflow-container",
      );
      if (!menu || !anchor || wrapper === menu.parentElement) return;
      reset();
      wrapper = menu.parentElement;
      const trigger = anchor;
      const currentWrapper = wrapper;
      const abort = new AbortController();
      controller = abort;
      menu.style.visibility = "hidden";
      frame = requestAnimationFrame(() => {
        const rect = menu.getBoundingClientRect();
        const size = {
          width: Math.max(160, rect.width),
          height: Math.max(1, Math.min(380, rect.height)),
        };
        if (!hasMenuSurfaces()) {
          const box = trigger.getBoundingClientRect();
          const placed = placeMenu(
            { x: box.x, y: box.y, width: box.width, height: box.height },
            size,
            { x: 0, y: 0, width: innerWidth, height: innerHeight },
          );
          Object.assign(currentWrapper!.style, {
            position: "fixed",
            left: `${placed.x}px`,
            top: `${placed.y}px`,
          });
          menu.style.visibility = "visible";
          return;
        }
        void openMenuSurface(trigger, size, {
          closeOnBlur: true,
          focusable: true,
          signal: abort.signal,
          onClosed: dismiss,
        })
          .then(async (next) => {
            if (abort.signal.aborted || !currentWrapper?.isConnected)
              return next.close();
            surface = next;
            next.container.classList.add("dockview-theme-studio");
            next.container.append(menu);
            Object.assign(menu.style, {
              position: "fixed",
              left: "8px",
              top: "8px",
              width: `${size.width}px`,
              maxWidth: "none",
              maxHeight: `${size.height}px`,
              visibility: "visible",
            });
            next.container.addEventListener("keydown", (event) => {
              if (event.key !== "Escape") return;
              event.preventDefault();
              dismiss();
              trigger.focus();
            });
            await next.show();
          })
          .catch((error) => {
            if (abort.signal.aborted) return;
            dismiss();
            window.dispatchEvent(
              new CustomEvent("studio:menu-error", { detail: error }),
            );
          });
      });
    });
    element.addEventListener("click", capture, true);
    observer.observe(element, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      element.removeEventListener("click", capture, true);
      dismiss();
      reset();
    };
  }, [root]);
}
