import { useEffect, type RefObject } from "react";
import type { BrowserRectangle } from "../../../desktop/browser/tab-contract";

export function useBrowserSurface(
  surface: RefObject<HTMLDivElement | null>,
  visible: boolean,
  display: (rectangle?: BrowserRectangle, offset?: { x: number; y: number }) => void,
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
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const obstructed = !!document.querySelector(
          '[aria-modal="true"], [role="dialog"], [role="tooltip"], .menu-surface, .toast-region .toast',
        );
        const rect = element.getBoundingClientRect();
        const left = rect.left + element.clientLeft;
        const top = rect.top + element.clientTop;
        const x = Math.max(0, Math.ceil(left));
        const y = Math.max(0, Math.ceil(top));
        const width = Math.floor(Math.min(rect.right, left + element.clientWidth, window.innerWidth)) - x;
        const height = Math.floor(Math.min(rect.bottom, top + element.clientHeight, window.innerHeight)) - y;
        const rectangle =
          visible && !dragging && !obstructed && width > 0 && height > 0
            ? { x, y, width, height }
            : undefined;
        const offset = rectangle ? {
          x: Math.max(0, Math.round(element.scrollLeft + x - left)),
          y: Math.max(0, Math.round(element.scrollTop + y - top)),
        } : undefined;
        const identity = rectangle ? JSON.stringify([rectangle, offset]) : "hidden";
        if (previous === identity) return;
        previous = identity;
        display(rectangle, offset);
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
    document.addEventListener("scroll", update, true);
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
      document.removeEventListener("scroll", update, true);
      window.removeEventListener("pointerdown", dragStart, true);
      window.removeEventListener("pointerup", dragEnd);
      window.removeEventListener("pointercancel", dragEnd);
      window.removeEventListener("blur", dragEnd);
      display();
    };
  }, [surface, visible, display, revision]);
}
