import { useEffect, type RefObject } from "react";
import type { DockviewPanelApi } from "dockview-react";

export function useActiveTabVisibility(
  ref: RefObject<HTMLDivElement | null>,
  api: DockviewPanelApi,
) {
  useEffect(() => {
    let tab: HTMLElement | null = null;
    let strip: HTMLElement | null = null;
    let frame = 0;
    let manuallyScrolled = false;
    const manual = () => {
      manuallyScrolled = true;
      cancelAnimationFrame(frame);
    };
    const observer = new ResizeObserver(() => reveal());
    const detach = () => {
      observer.disconnect();
      strip?.removeEventListener("wheel", manual);
      strip?.removeEventListener("touchstart", manual);
    };
    const attach = () => {
      const next = ref.current?.closest<HTMLElement>(".dv-tab") || null;
      const parent = next?.parentElement;
      if (!parent?.classList.contains("dv-tabs-container")) return false;
      if (strip === parent && tab === next) return true;
      detach();
      tab = next;
      strip = parent;
      observer.observe(strip);
      observer.observe(tab!);
      if (strip.parentElement) observer.observe(strip.parentElement);
      strip.addEventListener("wheel", manual, { passive: true });
      strip.addEventListener("touchstart", manual, { passive: true });
      return true;
    };
    const reveal = (selected = false) => {
      if (selected) manuallyScrolled = false;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        // React tab content can commit before Dockview attaches its tab strip.
        if (!attach() || !tab || !strip || !api.isVisible || manuallyScrolled)
          return;
        const bounds = strip.getBoundingClientRect();
        const viewport = strip.parentElement?.getBoundingClientRect();
        const box = tab.getBoundingClientRect();
        if (bounds.width <= 0) return;
        const left =
          Math.max(bounds.left, viewport?.width ? viewport.left : bounds.left) +
          2;
        const right =
          Math.min(
            bounds.right,
            viewport?.width ? viewport.right : bounds.right,
          ) - 2;
        const delta =
          box.width > right - left || box.left < left
            ? box.left - left
            : box.right > right
              ? box.right - right
              : 0;
        if (Math.abs(delta) > 0.5) strip.scrollLeft += delta;
      });
    };
    const visibility = api.onDidVisibilityChange(({ isVisible }) => {
      if (isVisible) reveal(true);
    });
    const active = api.onDidActiveChange(({ isActive }) => {
      if (isActive) reveal(true);
    });
    const group = api.onDidGroupChange(() => reveal(true));
    reveal();
    return () => {
      cancelAnimationFrame(frame);
      detach();
      visibility.dispose();
      active.dispose();
      group.dispose();
    };
  }, [ref, api]);
}
