import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../i18n";
import { IconButton } from "../../ui";
import { useModalFocus } from "../shared/use-modal-focus";

export function useObjectiveLayout(threshold = 760) {
  const ref = useRef<HTMLDivElement>(null);
  const [compact, setCompact] = useState<boolean | null>(null);
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    const measure = () => {
      const width = node.getBoundingClientRect().width;
      setCompact(width > 0 && width <= threshold);
    };
    measure();
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [threshold]);
  return { ref, compact };
}

export function ObjectiveStatusDrawer({
  children,
  close,
}: {
  children: ReactNode;
  close: () => void;
}) {
  const t = useTranslation();
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, close);
  return createPortal(
    <div
      className="modal-backdrop hyper-drawer-backdrop"
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <section
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={t("Objective status")}
        className="hyper-status-drawer"
      >
        <IconButton
          icon="close"
          label="Close objective status"
          className="hyper-drawer-close"
          onClick={close}
        />
        {children}
      </section>
    </div>,
    document.querySelector(".app") ?? document.body,
  );
}
