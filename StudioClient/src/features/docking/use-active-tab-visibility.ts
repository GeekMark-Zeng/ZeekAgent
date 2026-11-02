import { useEffect, type RefObject } from "react";
import type { DockviewPanelApi } from "dockview-react";

export function useActiveTabVisibility(
  ref: RefObject<HTMLDivElement | null>,
  api: DockviewPanelApi,
) {
  useEffect(() => {
    const tab = ref.current?.closest<HTMLElement>(".dv-tab");
    const strip = tab?.parentElement;
    if (!tab || !strip?.classList.contains("dv-tabs-container")) return;
    let frame = 0;
    let manuallyScrolled = false;
    const reveal = (selected = false) => {
      if (selected) manuallyScrolled = false;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!api.isVisible || manuallyScrolled || !tab.isConnected) return;
        const bounds = strip.getBoundingClientRect();
        const box = tab.getBoundingClientRect();
        if (bounds.width <= 0) return;
        const left = bounds.left + 2;
        const right = bounds.right - 2;
        const delta =
          box.width > right - left || box.left < left
            ? box.left - left
            : box.right > right
              ? box.right - right
              : 0;
        if (Math.abs(delta) > 0.5) strip.scrollLeft += delta;
      });
    };
    const manual = () => {
      manuallyScrolled = true;
      cancelAnimationFrame(frame);
    };
    const observer = new ResizeObserver(() => reveal());
    observer.observe(strip);
    observer.observe(tab);
    const visibility = api.onDidVisibilityChange(({ isVisible }) => {
      if (isVisible) reveal(true);
    });
    const active = api.onDidActiveChange(({ isActive }) => {
      if (isActive) reveal(true);
    });
    strip.addEventListener("wheel", manual, { passive: true });
    strip.addEventListener("touchstart", manual, { passive: true });
    reveal();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      visibility.dispose();
      active.dispose();
      strip.removeEventListener("wheel", manual);
      strip.removeEventListener("touchstart", manual);
    };
  }, [ref, api]);
}
