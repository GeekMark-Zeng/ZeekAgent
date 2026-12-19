import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type Ref,
} from "react";
import { Localized } from "../../../../../packages/design-system/i18n";

const minimum = 260;
const maximum = 720;
const defaultWidth = 328;
const clamp = (width: number, limit: number) =>
  Math.max(minimum, Math.min(limit, width));

export function ResizableInspector({
  children,
  ref,
  storageKey = "zeek-studio-workflow-inspector-width",
  label = "Resize node properties",
  panelClassName = "node-inspector",
  minContentWidth = 300,
}: {
  children: ReactNode;
  ref?: Ref<HTMLElement>;
  storageKey?: string;
  label?: string;
  panelClassName?: string;
  minContentWidth?: number;
}) {
  const separator = useRef<HTMLDivElement>(null);
  const [limit, setLimit] = useState(maximum);
  const [width, setWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(storageKey));
      return Number.isFinite(saved) && saved >= minimum
        ? clamp(saved, maximum)
        : defaultWidth;
    } catch {
      return defaultWidth;
    }
  });
  const drag = useRef<{
    pointerId: number;
    startX: number;
    width: number;
    preferred: number;
    latest: number;
  } | null>(null);
  const [dragging, setDragging] = useState(false);
  const effective = clamp(width, limit);
  const persist = (next: number) => {
    setWidth(next);
    try {
      localStorage.setItem(storageKey, String(next));
    } catch {
      /* Storage may be unavailable. */
    }
  };
  useEffect(() => {
    const layout = separator.current?.parentElement;
    if (!layout) return;
    const measure = () => {
      const available = layout.getBoundingClientRect().width;
      if (available > 0) setLimit(clamp(available - minContentWidth, maximum));
    };
    measure();
    const observer =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver(measure)
        : null;
    observer?.observe(layout);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [minContentWidth]);
  return (
    <>
      <Localized>
        <div
          ref={separator}
          className={`inspector-resizer ${dragging ? "dragging" : ""}`}
          role="separator"
          tabIndex={0}
          aria-label={label}
          aria-orientation="vertical"
          aria-valuemin={minimum}
          aria-valuemax={limit}
          aria-valuenow={Math.round(effective)}
          data-tooltip="Drag to resize. Double-click to reset."
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.focus();
            event.currentTarget.setPointerCapture(event.pointerId);
            drag.current = {
              pointerId: event.pointerId,
              startX: event.clientX,
              width: effective,
              preferred: width,
              latest: effective,
            };
            setDragging(true);
          }}
          onPointerMove={(event) => {
            if (!drag.current || drag.current.pointerId !== event.pointerId)
              return;
            const next = clamp(
              drag.current.width + drag.current.startX - event.clientX,
              limit,
            );
            drag.current.latest = next;
            setWidth(next);
          }}
          onPointerUp={(event) => {
            if (!drag.current || drag.current.pointerId !== event.pointerId)
              return;
            persist(drag.current.latest);
            drag.current = null;
            setDragging(false);
            event.currentTarget.releasePointerCapture(event.pointerId);
          }}
          onLostPointerCapture={() => {
            if (!drag.current) return;
            setWidth(drag.current.preferred);
            drag.current = null;
            setDragging(false);
          }}
          onDoubleClick={() => persist(clamp(defaultWidth, limit))}
          onKeyDown={(event) => {
            const next =
              event.key === "ArrowLeft"
                ? effective + 24
                : event.key === "ArrowRight"
                  ? effective - 24
                  : event.key === "Home"
                    ? minimum
                    : event.key === "End"
                      ? limit
                      : null;
            if (next !== null) {
              event.preventDefault();
              persist(clamp(next, limit));
            }
          }}
        />
      </Localized>
      <aside
        ref={ref}
        className={panelClassName}
        style={{ "--inspector-width": `${effective}px` } as CSSProperties}
      >
        {children}
      </aside>
    </>
  );
}
