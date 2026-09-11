import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { usePreferences } from "./preferences";

export const TOOLTIP_DELAY_MS = 1000;
const TOOLTIP_GAP = 6;
const VIEWPORT_PADDING = 8;

function AnchoredTooltip({
  text,
  anchor,
}: {
  text: string;
  anchor: HTMLElement;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{
    left: number;
    top: number;
  } | null>(null);
  useLayoutEffect(() => {
    const tip = ref.current;
    if (!tip) return;
    const box = anchor.getBoundingClientRect();
    const { width, height } = tip.getBoundingClientRect();
    let left = box.left + (box.width - width) / 2;
    let top = box.bottom + TOOLTIP_GAP;
    if (anchor.closest(".rail")) {
      left = box.right + TOOLTIP_GAP;
      top = box.top + (box.height - height) / 2;
      if (left + width > window.innerWidth - VIEWPORT_PADDING)
        left = box.left - width - TOOLTIP_GAP;
    } else if (top + height > window.innerHeight - VIEWPORT_PADDING) {
      top = box.top - height - TOOLTIP_GAP;
    }
    const clamp = (value: number, extent: number, viewport: number) =>
      Math.max(
        VIEWPORT_PADDING,
        Math.min(value, viewport - extent - VIEWPORT_PADDING),
      );
    setPosition({
      left: clamp(left, width, window.innerWidth),
      top: clamp(top, height, window.innerHeight),
    });
  }, [anchor, text]);
  return (
    <div
      ref={ref}
      id="zeek-tooltip"
      role="tooltip"
      className="app-tooltip"
      style={position ?? { left: 0, top: 0, visibility: "hidden" }}
    >
      {text}
    </div>
  );
}

export function TooltipLayer() {
  const { preferences } = usePreferences();
  const [tooltip, setTooltip] = useState<{
    text: string;
    anchor: HTMLElement;
  } | null>(null);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let target: HTMLElement | null = null;
    const hide = () => {
      clearTimeout(timer);
      target = null;
      setTooltip(null);
    };
    const show = (event: Event) => {
      const next =
        event.target instanceof Element
          ? event.target.closest<HTMLElement>("[data-tooltip]")
          : null;
      if (next === target) return;
      hide();
      if (!next || next.matches(":disabled") || !next.dataset.tooltip) return;
      target = next;
      timer = setTimeout(() => {
        if (!next.isConnected) return;
        setTooltip({
          text: next.dataset.tooltip!,
          anchor: next,
        });
      }, TOOLTIP_DELAY_MS);
    };
    const leave = (event: Event) => {
      const related = (event as MouseEvent).relatedTarget;
      if (!(related instanceof Node) || !target?.contains(related)) hide();
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") hide();
    };
    document.addEventListener("pointerover", show);
    document.addEventListener("pointerout", leave);
    document.addEventListener("focusin", show);
    document.addEventListener("focusout", hide);
    document.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", key);
    window.addEventListener("resize", hide);
    return () => {
      hide();
      document.removeEventListener("pointerover", show);
      document.removeEventListener("pointerout", leave);
      document.removeEventListener("focusin", show);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("scroll", hide, true);
      document.removeEventListener("keydown", key);
      window.removeEventListener("resize", hide);
    };
  }, [preferences.language]);
  return tooltip
    ? createPortal(<AnchoredTooltip {...tooltip} />, document.body)
    : null;
}
