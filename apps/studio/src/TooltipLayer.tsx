import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { usePreferences } from "./preferences";

export const TOOLTIP_DELAY_MS = 1000;
const TOOLTIP_GAP = 6;
const VIEWPORT_PADDING = 8;

function AnchoredTooltip({
  text,
  anchor,
  description,
}: {
  text: string;
  anchor: HTMLElement;
  description?: string;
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
    const viewport = anchor.ownerDocument.defaultView ?? window;
    const { width, height } = tip.getBoundingClientRect();
    let left = box.left + (box.width - width) / 2;
    let top = box.bottom + TOOLTIP_GAP;
    if (anchor.closest(".rail")) {
      left = box.right + TOOLTIP_GAP;
      top = box.top + (box.height - height) / 2;
      if (left + width > viewport.innerWidth - VIEWPORT_PADDING)
        left = box.left - width - TOOLTIP_GAP;
    } else if (top + height > viewport.innerHeight - VIEWPORT_PADDING) {
      top = box.top - height - TOOLTIP_GAP;
    }
    const clamp = (value: number, extent: number, viewport: number) =>
      Math.max(
        VIEWPORT_PADDING,
        Math.min(value, viewport - extent - VIEWPORT_PADDING),
      );
    setPosition({
      left: clamp(left, width, viewport.innerWidth),
      top: clamp(top, height, viewport.innerHeight),
    });
  }, [anchor, text, description]);
  return (
    <div
      ref={ref}
      id="zeek-tooltip"
      role="tooltip"
      className={`app-tooltip${description ? " tab-tooltip" : ""}`}
      style={position ?? { left: 0, top: 0, visibility: "hidden" }}
    >
      {description ? (
        <>
          <strong>{text}</strong>
          <p>{description}</p>
        </>
      ) : (
        text
      )}
    </div>
  );
}

export function TooltipLayer({
  ownerDocument = document,
}: {
  ownerDocument?: Document;
}) {
  const { preferences } = usePreferences();
  const [tooltip, setTooltip] = useState<{
    text: string;
    anchor: HTMLElement;
    description?: string;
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
        (event.target as Element)?.nodeType === 1
          ? (event.target as Element).closest<HTMLElement>("[data-tooltip]")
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
          description: next.dataset.tooltipDescription,
        });
      }, TOOLTIP_DELAY_MS);
    };
    const leave = (event: Event) => {
      const related = (event as MouseEvent).relatedTarget;
      if (!(related as Node)?.nodeType || !target?.contains(related as Node))
        hide();
    };
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") hide();
    };
    const document = ownerDocument;
    const viewport = document.defaultView;
    const scroll = (event: Event) => {
      const scroller = event.target as Node | null;
      if (scroller === document || (target && scroller?.contains?.(target)))
        hide();
    };
    document.addEventListener("pointerover", show);
    document.addEventListener("pointerout", leave);
    document.addEventListener("focusin", show);
    document.addEventListener("focusout", hide);
    document.addEventListener("scroll", scroll, true);
    document.addEventListener("keydown", key);
    viewport?.addEventListener("resize", hide);
    return () => {
      hide();
      document.removeEventListener("pointerover", show);
      document.removeEventListener("pointerout", leave);
      document.removeEventListener("focusin", show);
      document.removeEventListener("focusout", hide);
      document.removeEventListener("scroll", scroll, true);
      document.removeEventListener("keydown", key);
      viewport?.removeEventListener("resize", hide);
    };
  }, [preferences.language, ownerDocument]);
  return tooltip
    ? createPortal(<AnchoredTooltip {...tooltip} />, tooltip.anchor.closest("[popover]") ?? ownerDocument.body)
    : null;
}
