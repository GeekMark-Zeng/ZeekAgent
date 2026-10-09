import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { Localized } from "../i18n";

const storageKey = "zeek-studio-explorer-width";
const minimum = 220;
const maximum = 480;
const defaultWidth = 220;
const clamp = (value: number, limit = maximum) =>
  Math.max(minimum, Math.min(limit, value));
const viewportLimit = () => clamp(window.innerWidth - 80);

export function ResizableExplorer({
  children,
  visible,
  overlay,
}: {
  children: ReactNode;
  visible: boolean;
  overlay: boolean;
}) {
  const [width, setWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem(storageKey));
      return Number.isFinite(saved) && saved >= minimum
        ? clamp(saved)
        : defaultWidth;
    } catch {
      return defaultWidth;
    }
  });
  const [limit, setLimit] = useState(viewportLimit);
  const [dragging, setDragging] = useState(false);
  const handle = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    pointerId: number;
    startX: number;
    width: number;
    preferred: number;
    latest: number;
  } | null>(null);
  const effective = clamp(width, limit);
  const persist = (next: number) => {
    setWidth(next);
    try {
      localStorage.setItem(storageKey, String(next));
    } catch {
      /* Resizing remains available when local storage is unavailable. */
    }
  };
  const cancel = useCallback(() => {
    const previous = drag.current;
    if (!previous) return;
    drag.current = null;
    setWidth(previous.preferred);
    setDragging(false);
    if (handle.current?.hasPointerCapture?.(previous.pointerId))
      handle.current.releasePointerCapture(previous.pointerId);
  }, []);
  useEffect(() => {
    const resize = () => {
      cancel();
      setLimit(viewportLimit());
    };
    window.addEventListener("resize", resize);
    window.addEventListener("blur", cancel);
    return () => {
      window.removeEventListener("resize", resize);
      window.removeEventListener("blur", cancel);
    };
  }, [cancel]);
  useEffect(() => {
    if (!visible) cancel();
  }, [visible, cancel]);
  useEffect(() => {
    if (!dragging) return;
    document.body.classList.add("resizing-explorer");
    return () => document.body.classList.remove("resizing-explorer");
  }, [dragging]);
  return (
    <Localized>
      <aside
        id="session-explorer"
        className={`explorer ${overlay ? "explorer-overlay" : ""}`}
        hidden={!visible}
        style={{ "--explorer-width": `${effective}px` } as CSSProperties}
      >
        {children}
        <div
          ref={handle}
          className={`explorer-resizer ${dragging ? "dragging" : ""}`}
          role="separator"
          tabIndex={0}
          aria-label="Resize sidebar"
          aria-controls="session-explorer"
          aria-orientation="vertical"
          aria-valuemin={minimum}
          aria-valuemax={limit}
          aria-valuenow={Math.round(effective)}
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
              drag.current.width + event.clientX - drag.current.startX,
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
          onPointerCancel={cancel}
          onLostPointerCapture={cancel}
          onDoubleClick={() => persist(clamp(defaultWidth, limit))}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              cancel();
              return;
            }
            const next =
              event.key === "ArrowLeft"
                ? effective - 24
                : event.key === "ArrowRight"
                  ? effective + 24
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
      </aside>
    </Localized>
  );
}
