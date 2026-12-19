import {
  createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { record, text } from "../../../../../packages/client-core/records";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";

export type MessageQuote = { message_id: string; excerpt: string; objective_id?: string; source_task_id?: string };

export function readMessageQuote(value: unknown): MessageQuote | undefined {
  const quote = record(value);
  if (!text(quote.message_id) || !text(quote.excerpt)) return undefined;
  const objective = text(quote.objective_id);
  const task = text(quote.source_task_id);
  return { message_id: text(quote.message_id), excerpt: text(quote.excerpt),
    ...(objective && { objective_id: objective }), ...(task && { source_task_id: task }) };
}

interface QuoteActions {
  offer: (bubble: HTMLElement, at: { x: number; y: number }) => boolean;
  jump: (quote: MessageQuote) => void;
}

export const QuoteActionsContext = createContext<QuoteActions | null>(null);

export function QuotePreview({ quote, remove, pending }: {
  quote: MessageQuote; remove?: () => void; pending?: boolean;
}) {
  const t = useTranslation();
  const actions = useContext(QuoteActionsContext);
  return remove ? (
    <div className="hyper-quote-preview" role="group" aria-label={t("Quoted message")}>
      <Glyph name="back" size={14} />
      <span data-no-i18n>{quote.excerpt}</span>
      <IconButton type="button" icon="close" label="Remove quote" onClick={remove} />
    </div>
  ) : (
    <button type="button" className="hyper-quote-preview" disabled={!actions || pending}
      aria-label={t("Jump to quoted message")} onClick={() => actions?.jump(quote)}>
      <Glyph name="back" size={14} />
      <span data-no-i18n>{quote.excerpt}</span>
    </button>
  );
}

export function useQuoteMenu(onQuote?: (quote: MessageQuote) => void) {
  const t = useTranslation();
  const [menu, setMenu] = useState<{ bubble: HTMLElement; quote: MessageQuote; x: number; y: number }>();
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const dismiss = (event: Event) => {
      if (!menuRef.current?.contains(event.target as Node)) setMenu(undefined);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setMenu(undefined);
        menu.bubble.focus({ preventScroll: true });
      }
    };
    window.addEventListener("pointerdown", dismiss, true);
    window.addEventListener("scroll", dismiss, true);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("pointerdown", dismiss, true);
      window.removeEventListener("scroll", dismiss, true);
      window.removeEventListener("keydown", escape);
    };
  }, [menu]);
  useLayoutEffect(() => {
    menuRef.current?.querySelector("button")?.focus({ preventScroll: true });
  }, [menu]);
  function offer(bubble: HTMLElement, at: { x: number; y: number }) {
    const id = bubble.dataset.messageId;
    const content = bubble.querySelector(".message-content");
    if (!onQuote || !id || !content) return false;
    const parts = [...content.childNodes].filter(node =>
      !(node instanceof HTMLElement && node.classList.contains("hyper-quote-preview")));
    const full = parts.map(node => node instanceof HTMLElement ? node.innerText ?? node.textContent : node.textContent)
      .join(" ").trim().replace(/\s+/gu, " ");
    if (!full) return false;
    const characters = Array.from(full);
    const excerpt = characters.length > 240 ? characters.slice(0, 239).join("").trimEnd() + "…" : full;
    setMenu({ bubble, quote: { message_id: id, excerpt }, ...at });
    return true;
  }
  const popup: ReactNode = menu && createPortal(
    <div ref={menuRef} className="hyper-quote-menu" role="menu" aria-label={t("Message actions")}
      style={{
        left: Math.max(6, Math.min(menu.x, window.innerWidth - 166)),
        top: Math.max(6, Math.min(menu.y, window.innerHeight - 46)),
      }}>
      <button type="button" role="menuitem" onClick={() => {
        setMenu(undefined);
        onQuote?.(menu.quote);
      }}>
        <Glyph name="back" size={15} /> {t("Reply")}
      </button>
    </div>,
    document.body,
  );
  return { offer, popup };
}
