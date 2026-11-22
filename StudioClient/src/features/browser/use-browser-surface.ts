import { useEffect, type RefObject } from "react";
import type { BrowserRectangle } from "../../../desktop/browser/tab-contract";

export function useBrowserSurface(
  surface: RefObject<HTMLDivElement | null>,
  visible: boolean,
  display: (rectangle?: BrowserRectangle) => void,
  revision = "",
) {
  useEffect(() => {
    const element = surface.current;
    if (!element) return;
    if (!visible) {
      display();
      return;
    }
    let frame = 0;
    let previous = "";
    let dragging = false;
    const update = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const obstructed = !!document.querySelector(
          '[aria-modal="true"], [role="dialog"], [role="tooltip"], .menu-surface, .toast-region .toast',
        );
        const rect = element.getBoundingClientRect();
        const x = Math.max(0, Math.ceil(rect.x));
        const y = Math.max(0, Math.ceil(rect.y));
        const width = Math.min(element.clientWidth, window.innerWidth - x);
        const height = Math.min(element.clientHeight, window.innerHeight - y);
        const rectangle =
          visible && !dragging && !obstructed && width > 0 && height > 0
            ? { x, y, width, height }
            : undefined;
        const identity = JSON.stringify(rectangle) || "hidden";
        if (previous === identity) return;
        previous = identity;
        display(rectangle);
      });
    };
    const observer = new ResizeObserver(update);
    observer.observe(element);
    const mutations = new MutationObserver(update);
    mutations.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-modal", "class"],
    });
    const dragStart = (event: PointerEvent) => {
      if (
        event.target instanceof Element &&
        event.target.closest(".dv-tab, .dv-floating-titlebar, .dv-sash, .sash")
      ) {
        dragging = true;
        update();
      }
    };
    const dragEnd = () => {
      dragging = false;
      update();
    };
    const resized = () => {
      // The native host has hidden the old surface, even when this panel kept the same bounds.
      previous = "";
      update();
    };
    window.addEventListener("resize", resized);
    window.addEventListener("pointerdown", dragStart, true);
    window.addEventListener("pointerup", dragEnd);
    window.addEventListener("pointercancel", dragEnd);
    window.addEventListener("blur", dragEnd);
    update();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      mutations.disconnect();
      window.removeEventListener("resize", resized);
      window.removeEventListener("pointerdown", dragStart, true);
      window.removeEventListener("pointerup", dragEnd);
      window.removeEventListener("pointercancel", dragEnd);
      window.removeEventListener("blur", dragEnd);
      display();
    };
  }, [surface, visible, display, revision]);
}
