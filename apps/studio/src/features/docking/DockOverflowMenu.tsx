import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type RefObject } from "react";
import { createPortal } from "react-dom";
import type { DockviewApi, IDockviewPanel } from "dockview-react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { useMenuSurface } from "../shared/use-menu-surface";
import { panelIcons, panelKind, panelTitle } from "./layout";

interface OverflowItem {
  tab: HTMLElement;
  panel: IDockviewPanel;
}

function hiddenTabs(trigger: HTMLElement, api: DockviewApi) {
  const strip = trigger.closest(".dv-tabs-and-actions-container")?.querySelector(".dv-tabs-container");
  const items: OverflowItem[] = [];
  if (!strip) return items;
  const area = strip.getBoundingClientRect();
  for (const tab of strip.querySelectorAll<HTMLElement>(":scope > .dv-tab")) {
    const box = tab.getBoundingClientRect();
    if (box.left >= area.left && box.right <= area.right) continue;
    const id = tab.querySelector<HTMLElement>("[data-dock-tab]")?.dataset.dockTab;
    const panel = id && api.getPanel(id);
    if (panel && panelKind(panel.id)) items.push({ tab, panel });
  }
  return items;
}

// Keep Dockview's overflow count and tab order. Create our own short-lived rows instead of
// adopting its long-lived React tab portals into a window that will be destroyed on close.
export function DockOverflowMenu({
  root,
  api,
  transient,
}: {
  root: RefObject<HTMLDivElement | null>;
  api: DockviewApi | null;
  transient: boolean;
}) {
  const t = useTranslation();
  const anchor = useRef<HTMLElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [items, setItems] = useState<OverflowItem[]>([]);
  const [input, setInput] = useState<"keyboard" | "pointer">("pointer");
  const open = items.length > 0;
  const close = (focus = false) => {
    setItems([]);
    if (focus) anchor.current?.focus();
  };
  const surface = useMenuSurface({
    open,
    anchor,
    panel,
    width: 256,
    onClose: () => close(),
  });

  useEffect(() => {
    const dock = root.current;
    if (!dock || !api) return;
    const toggle = (event: Event) => {
      if (!(event.target instanceof Element)) return;
      const trigger = event.target.closest<HTMLElement>(".dv-tabs-overflow-dropdown-root");
      if (!trigger || !dock.contains(trigger)) return;
      if (event instanceof KeyboardEvent && !["Enter", " ", "ArrowDown"].includes(event.key)) return;
      event.stopPropagation();
      event.preventDefault();
      const same = anchor.current === trigger;
      anchor.current = trigger;
      setInput(event instanceof KeyboardEvent ? "keyboard" : "pointer");
      const next = hiddenTabs(trigger, api);
      setItems((previous) => (previous.length && same ? [] : next));
    };
    dock.addEventListener("click", toggle, true);
    dock.addEventListener("keydown", toggle, true);
    return () => {
      dock.removeEventListener("click", toggle, true);
      dock.removeEventListener("keydown", toggle, true);
    };
  }, [api, root]);

  useEffect(() => {
    const trigger = anchor.current;
    if (!open || !trigger || !api) return;
    const dismiss = () => setItems([]);
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!panel.current?.contains(target) && !trigger.contains(target)) dismiss();
    };
    trigger.setAttribute("aria-expanded", "true");
    const removed = api.onDidRemovePanel(dismiss);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", dismiss);
    if (!surface.native) window.addEventListener("blur", dismiss);
    return () => {
      trigger.setAttribute("aria-expanded", "false");
      if (anchor.current === trigger) anchor.current = null;
      removed.dispose();
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("blur", dismiss);
    };
  }, [api, open, surface.native]);

  useEffect(() => {
    if (open && surface.ready) panel.current?.querySelector<HTMLButtonElement>("[data-dock-tab]")?.focus();
  }, [open, surface.ready]);

  if (!open) return null;
  const navigate = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    setInput("keyboard");
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      (event.target as HTMLElement).closest("button")?.click();
    } else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("[data-dock-tab]"));
      const row = (event.target as Element).closest(".overflow-tab");
      const index = buttons.findIndex((button) => row?.contains(button));
      const direction = event.key === "ArrowUp" ? -1 : 1;
      let next = (buttons.length + index + direction) % buttons.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = buttons.length - 1;
      buttons[next]?.focus();
    }
  };
  return createPortal(
    <div
      ref={panel}
      className="dv-tabs-overflow-container studio-overflow-menu"
      style={surface.style}
      role="menu"
      aria-label={t("Hidden tabs")}
      data-input-modality={input}
      onKeyDown={navigate}
      onPointerMoveCapture={() => setInput("pointer")}
    >
      {items.map(({ tab, panel: item }) => {
        const kind = panelKind(item.id)!;
        const title = kind === "browser" && item.api.title ? item.api.title : panelTitle(item.id, t);
        return (
          <div className="overflow-tab" key={item.id}>
            <button
              type="button"
              role="menuitem"
              data-dock-tab={item.id}
              aria-current={item.api.isActive || undefined}
              onClick={() => {
                close();
                tab.scrollIntoView?.({ block: "nearest", inline: "nearest" });
                item.api.setActive();
                tab.focus({ preventScroll: true });
              }}
            >
              <Glyph name={panelIcons[kind]} size={16} />
              <span data-no-i18n>{title}</span>
            </button>
            {!transient && (
              <IconButton
                icon="close"
                label={`${t("Close panel")}: ${title}`}
                onClick={() => {
                  close(true);
                  item.api.close();
                }}
              />
            )}
          </div>
        );
      })}
    </div>,
    surface.target,
  );
}
