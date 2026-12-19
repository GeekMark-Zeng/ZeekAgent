import { useEffect, useRef } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";

/** An existing overflow button must not keep the last tab clipped after a resize. */
export function useTabStripCapacity(groupId: string, active: boolean) {
  const anchor = useRef<HTMLDivElement>(null);
  const t = useTranslation();
  useEffect(() => {
    if (!active) return;
    let release: (() => void) | undefined;
    const frame = requestAnimationFrame(() => {
      const header = anchor.current?.closest<HTMLElement>(
        ".dv-tabs-and-actions-container",
      );
      const strip = header?.querySelector<HTMLElement>(".dv-tabs-container");
      if (!header || !strip) return;
      const actions = [...header.children].filter((el) =>
        el.matches(
          ".dv-pre-actions-container,.dv-left-actions-container,.dv-right-actions-container",
        ),
      );
      const measure = () => {
        const tabs = strip.querySelectorAll<HTMLElement>(":scope > .dv-tab");
        if (!tabs.length) return;
        const style = getComputedStyle(tabs[0]);
        const margins = parseFloat(style.marginLeft) + parseFloat(style.marginRight);
        const minimum = parseFloat(style.minWidth) + margins;
        const menu = header.querySelector<HTMLElement>(".dv-tabs-overflow-dropdown-root");
        if (menu) {
          menu.tabIndex = 0;
          menu.setAttribute("role", "button");
          menu.setAttribute("aria-haspopup", "menu");
          menu.setAttribute("aria-label", t("Hidden tabs"));
        }
        const fixed = actions.reduce(
          (sum, el) => sum + el.getBoundingClientRect().width,
          0,
        );
        const available =
          header.clientWidth -
          fixed +
          (menu?.getBoundingClientRect().width || 0);
        const fit = minimum > 0 && minimum * tabs.length <= available;
        header.toggleAttribute("data-tabs-fit", fit);
        // The overflow button takes space only when needed. Split what remains
        // across whole tabs, leaving the normal flex sizing untouched otherwise.
        const width = strip.clientWidth;
        const slots = Math.floor(width / minimum);
        if (!fit && slots > 0 && slots < tabs.length) {
          strip.style.setProperty("--studio-tab-flex", `0 0 ${width / slots - margins}px`);
        } else {
          strip.style.removeProperty("--studio-tab-flex");
        }
      };
      const resize = new ResizeObserver(measure);
      for (const element of [header, ...actions]) resize.observe(element);
      const children = new MutationObserver(measure);
      children.observe(strip, { childList: true });
      measure();
      const releaseIndicator = bindTabIndicator(strip);
      release = () => {
        releaseIndicator?.();
        resize.disconnect();
        children.disconnect();
        header.removeAttribute("data-tabs-fit");
        strip.style.removeProperty("--studio-tab-flex");
      };
    });
    return () => {
      cancelAnimationFrame(frame);
      release?.();
    };
  }, [groupId, active, t]);
  return anchor;
}
