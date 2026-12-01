import type { ComponentPropsWithoutRef, ReactNode } from "react";
import { Localized } from "../../i18n";

export function ConversationMessage({
  author,
  as: Element = "article",
  className,
  children,
  footer,
  ...attributes
}: ComponentPropsWithoutRef<"article"> & { author: string; as?: "article" | "div" | "section"; footer?: ReactNode }) {
  return (
    <Localized>
      <Element
        {...attributes}
        className={["message", author, className].filter(Boolean).join(" ")}
        data-message-role={author}
        tabIndex={-1}
      >
        <div className="message-content">{children}</div>
        {footer}
      </Element>
    </Localized>
  );
}
