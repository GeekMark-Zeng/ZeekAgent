import { useEffect, useRef } from "react";
import { useTranslation } from "../../i18n";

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
        const minimum =
          parseFloat(style.minWidth) +
          parseFloat(style.marginLeft) +
          parseFloat(style.marginRight);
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
        header.toggleAttribute(
          "data-tabs-fit",
          minimum > 0 && minimum * tabs.length <= available,
        );
      };
      const resize = new ResizeObserver(measure);
      for (const element of [header, ...actions]) resize.observe(element);
      const children = new MutationObserver(measure);
      children.observe(strip, { childList: true });
      measure();
      release = () => {
        resize.disconnect();
        children.disconnect();
        header.removeAttribute("data-tabs-fit");
      };
    });
    return () => {
      cancelAnimationFrame(frame);
      release?.();
    };
  }, [groupId, active, t]);
  return anchor;
}
