import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";

function MessagePreview({
  message,
  index,
  anchor,
  viewport,
  id,
}: {
  message: RecordValue;
  index: number;
  anchor: HTMLElement;
  viewport: HTMLElement;
  id: string;
}) {
  const t = useTranslation();
  const panel = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ left: number; top: number }>();
  const preview = records(message.content_blocks)
    .filter((block) => block.type === "text")
    .map((block) => text(block.text))
    .join("\n")
    .trim();
  useLayoutEffect(() => {
    if (!panel.current) return;
    const row = anchor.getBoundingClientRect();
    const bounds = viewport.getBoundingClientRect();
    const box = panel.current.getBoundingClientRect();
    setPosition({
      left: Math.max(
        8,
        Math.min(row.right + 8, window.innerWidth - box.width - 8),
      ),
      top: Math.max(
        bounds.top + 8,
        Math.min(
          row.top + row.height / 2 - box.height / 2,
          bounds.bottom - box.height - 8,
        ),
      ),
    });
  }, [message, anchor, viewport]);
  return createPortal(
    <div
      ref={panel}
      id={id}
      role="tooltip"
      className="message-navigation-preview"
      style={{
        ...position,
        visibility: position ? "visible" : "hidden",
        maxHeight: Math.max(64, viewport.clientHeight - 16),
      }}
    >
      <strong>
        {t("Message")} {index + 1}
      </strong>
      <p data-no-i18n>
        {preview ? preview.slice(0, 800) : t("Message with attachments")}
      </p>
    </div>,
    document.body,
  );
}

export function MessageNavigation({
  messages,
  activeId,
  onJump,
  viewport,
}: {
  messages: RecordValue[];
  activeId: string;
  onJump: (id: string) => void;
  viewport: HTMLElement;
}) {
  const t = useTranslation();
  const tooltipId = useId();
  const rail = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState<{ id: string; anchor: HTMLElement }>();
  const index = messages.findIndex((message) => message.id === preview?.id);
  const hide = useCallback(() => setPreview(undefined), []);
  useEffect(() => {
    if (!preview) return;
    document.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      document.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [preview, hide]);
  useLayoutEffect(() => {
    const element = rail.current;
    if (!element) return;
    const reveal = () => {
      const selected = element.querySelector<HTMLElement>(
        '[aria-current="location"]',
      );
      if (!selected || element.clientHeight <= 0) return;
      const item = selected.getBoundingClientRect();
      const bounds = element.getBoundingClientRect();
      if (item.top < bounds.top) element.scrollTop += item.top - bounds.top;
      else if (item.bottom > bounds.bottom)
        element.scrollTop += item.bottom - bounds.bottom;
    };
    reveal();
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(reveal);
    observer?.observe(element);
    return () => observer?.disconnect();
  }, [activeId, messages.length]);
  return (
    <>
      <nav
        className="message-navigation"
        aria-label={t("Message navigation")}
        onScroll={hide}
      >
        <div className="message-navigation-marks" ref={rail}>
          {messages.map((message, index) => (
            <button
              key={text(message.id)}
              type="button"
              aria-label={`${t("Go to message")} ${index + 1}`}
              aria-current={message.id === activeId ? "location" : undefined}
              aria-describedby={
                preview?.id === message.id ? tooltipId : undefined
              }
              tabIndex={
                message.id === activeId || (!activeId && !index) ? 0 : -1
              }
              onPointerEnter={(event) =>
                setPreview({
                  id: text(message.id),
                  anchor: event.currentTarget,
                })
              }
              onPointerLeave={hide}
              onFocus={(event) =>
                setPreview({
                  id: text(message.id),
                  anchor: event.currentTarget,
                })
              }
              onBlur={hide}
              onClick={() => onJump(text(message.id))}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  hide();
                  return;
                }
                const target =
                  event.key === "ArrowDown"
                    ? Math.min(messages.length - 1, index + 1)
                    : event.key === "ArrowUp"
                      ? Math.max(0, index - 1)
                      : event.key === "Home"
                        ? 0
                        : event.key === "End"
                          ? messages.length - 1
                          : null;
                if (target === null) return;
                event.preventDefault();
                const buttons =
                  event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
                    "button",
                  );
                buttons?.[target].focus();
                onJump(text(messages[target].id));
              }}
            >
              <span aria-hidden="true" />
            </button>
          ))}
        </div>
      </nav>
      {preview && index >= 0 && (
        <MessagePreview
          message={messages[index]}
          index={index}
          anchor={preview.anchor}
          viewport={viewport}
          id={tooltipId}
        />
      )}
    </>
  );
}
