import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import { Localized } from "../../../../packages/design-system/i18n";
import {
  clampExplorerWidth as clamp,
  defaultExplorerWidth as defaultWidth,
  minimumExplorerWidth as minimum,
  type ExplorerSizing,
} from "./explorer-width";

export function ResizableExplorer({
  children,
  visible,
  overlay,
  sizing,
}: {
  children: ReactNode;
  visible: boolean;
  overlay: boolean;
  sizing: ExplorerSizing;
}) {
  const {
    width: effective,
    preferred: width,
    limit,
    resize: setWidth,
    commit: persist,
  } = sizing;
  const [dragging, setDragging] = useState(false);
  const handle = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    pointerId: number;
    startX: number;
    width: number;
    preferred: number;
    latest: number;
  } | null>(null);
  const cancel = useCallback(() => {
    const previous = drag.current;
    if (!previous) return;
    drag.current = null;
    setWidth(previous.preferred);
    setDragging(false);
    if (handle.current?.hasPointerCapture?.(previous.pointerId))
      handle.current.releasePointerCapture(previous.pointerId);
  }, [setWidth]);
  const finish = useCallback(() => {
    const previous = drag.current;
    if (!previous) return;
    drag.current = null;
    persist(previous.latest);
    setDragging(false);
    if (handle.current?.hasPointerCapture?.(previous.pointerId))
      handle.current.releasePointerCapture(previous.pointerId);
  }, [persist]);
  useEffect(() => {
    window.addEventListener("resize", cancel);
    window.addEventListener("blur", cancel);
    return () => {
      window.removeEventListener("resize", cancel);
      window.removeEventListener("blur", cancel);
    };
  }, [cancel]);
  useEffect(() => {
    if (!visible) finish();
  }, [visible, finish]);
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
            finish();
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
