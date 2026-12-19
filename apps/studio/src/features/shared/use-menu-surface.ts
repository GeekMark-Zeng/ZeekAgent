import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { placeMenu } from "../../../../../contracts/ipc/menus";
import {
  hasMenuSurfaces,
  openMenuSurface,
  type MenuSurface,
} from "./menu-surface";

export function useMenuSurface({
  open,
  anchor,
  panel,
  width,
  closeOnBlur = true,
  focusable = true,
  renderInWindow = false,
  onClose,
}: {
  open: boolean;
  anchor: RefObject<HTMLElement | null>;
  panel: RefObject<HTMLElement | null>;
  width: number | "trigger";
  closeOnBlur?: boolean;
  focusable?: boolean;
  renderInWindow?: boolean;
  onClose(): void;
}) {
  const close = useRef(onClose);
  close.current = onClose;
  const native = !renderInWindow && hasMenuSurfaces();
  const surface = useRef<MenuSurface | null>(null);
  const [target, setTarget] = useState<HTMLElement | null>(null);
  const [style, setStyle] = useState<{
    left: number;
    top: number;
    width: number;
    maxHeight: number;
  } | null>(null);
  const [ready, setReady] = useState(false);
  const measured = useRef({ width: 0, height: 0, closeOnBlur });
  useLayoutEffect(() => {
    if (!open || !native || !anchor.current || !panel.current) return;
    const controller = new AbortController();
    const element = panel.current;
    const trigger = anchor.current;
    const desiredWidth =
      width === "trigger" ? trigger.getBoundingClientRect().width : width;
    element.style.width = `${desiredWidth}px`;
    const size = {
      width: Math.max(1, desiredWidth),
      height: Math.max(1, element.getBoundingClientRect().height),
    };
    measured.current = { ...size, closeOnBlur };
    void openMenuSurface(trigger, size, {
      closeOnBlur,
      focusable,
      signal: controller.signal,
      onClosed: () => close.current(),
    })
      .then((next) => {
        if (controller.signal.aborted) return next.close();
        surface.current = next;
        setTarget(next.container);
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        window.dispatchEvent(
          new CustomEvent("studio:menu-error", { detail: error }),
        );
        close.current();
      });
    return () => {
      controller.abort();
      surface.current?.close();
      surface.current = null;
      setTarget(null);
      setStyle(null);
      setReady(false);
    };
  }, [open, native]);
  useLayoutEffect(() => {
    if (!open || !anchor.current || !panel.current) return;
    const trigger = anchor.current;
    const element = panel.current;
    let revision = 0;
    const measure = () => {
      const rect = trigger.getBoundingClientRect();
      const desiredWidth = width === "trigger" ? rect.width : width;
      const previousWidth = element.style.width;
      const previousHeight = element.style.maxHeight;
      const measuredWidth =
        native && ready
          ? (style?.width ?? desiredWidth)
          : Math.min(desiredWidth, window.innerWidth - 16);
      element.style.width = `${Math.max(1, measuredWidth)}px`;
      element.style.maxHeight = "380px";
      const size = {
        width: Math.max(1, desiredWidth),
        height: Math.max(1, element.getBoundingClientRect().height),
      };
      element.style.maxHeight = previousHeight;
      element.style.width = previousWidth;
      if (native) {
        const current = surface.current;
        if (!current) return;
        if (
          measured.current.width === size.width &&
          measured.current.height === size.height &&
          measured.current.closeOnBlur === closeOnBlur &&
          ready
        )
          return;
        // Only a replacement request can supersede an in-flight layout.
        const serial = ++revision;
        measured.current = { ...size, closeOnBlur };
        void current
          .update(size, closeOnBlur)
          .then((info) => {
            if (serial !== revision) return;
            setStyle({
              left: 8,
              top: 8,
              width: info.width,
              maxHeight: info.height,
            });
            setReady(true);
          })
          .catch((error) => {
            if (serial !== revision) return;
            window.dispatchEvent(
              new CustomEvent("studio:menu-error", { detail: error }),
            );
            close.current();
          });
      } else {
        const placement = placeMenu(
          { x: rect.left, y: rect.top, width: rect.width, height: rect.height },
          size,
          { x: 0, y: 0, width: window.innerWidth, height: window.innerHeight },
        );
        setStyle((previous) =>
          previous &&
          previous.left === placement.x &&
          previous.top === placement.y &&
          previous.width === placement.width &&
          previous.maxHeight === placement.height
            ? previous
            : {
                left: placement.x,
                top: placement.y,
                width: placement.width,
                maxHeight: placement.height,
              },
        );
        setReady(true);
      }
    };
    measure();
    // The trigger and menu may belong to different windows. Each document must
    // own its observations. Never write layout during resize notification delivery.
    let frame = 0;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (trigger.isConnected && element.isConnected) measure();
      });
    };
    const observe = (node: HTMLElement) => {
      const Observer = node.ownerDocument.defaultView?.ResizeObserver;
      if (!Observer) return;
      const observer = new Observer(schedule);
      observer.observe(node);
      return observer;
    };
    const menuSize = observe(element);
    const triggerSize = observe(trigger);
    const content = new MutationObserver(schedule);
    content.observe(element, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    return () => {
      revision++;
      cancelAnimationFrame(frame);
      menuSize?.disconnect();
      triggerSize?.disconnect();
      content.disconnect();
    };
  }, [open, native, width, target, closeOnBlur, ready]);
  useLayoutEffect(() => {
    if (ready && surface.current)
      void surface.current.show().catch(() => close.current());
  }, [ready, target]);
  return {
    target: target ?? anchor.current?.ownerDocument.body ?? document.body,
    style: style
      ? {
          ...style,
          visibility: ready ? ("visible" as const) : ("hidden" as const),
        }
      : {
          left: 0,
          top: 0,
          width: typeof width === "number" ? width : 320,
          maxHeight: 380,
          visibility: "hidden" as const,
        },
    ready,
    native,
  };
}
