import { useLayoutEffect, useRef, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { record, text, type RecordValue } from "../../state/records";
import { Glyph, IconButton } from "../../ui";
import { MessageFooter, MessageTime } from "../conversation/MessageFooter";
import { MessageNavigation } from "../conversation/MessageNavigation";
import { useConversationScroll } from "../conversation/use-conversation-scroll";
import "../conversation/conversation-navigation.css";

function asUserMessage(row: RecordValue): RecordValue {
  return {
    id: row.id,
    role: "user",
    created_at: row.created_at,
    content_blocks: [{ type: "text", text: text(row.text) }],
  };
}

export function UserInstruction({
  row,
  status,
  pending = false,
}: {
  row: RecordValue;
  status: string;
  pending?: boolean;
}) {
  const t = useTranslation();
  return (
    <div
      role="group"
      className="message user hyper-input-message"
      data-message-id={pending ? undefined : text(row.id)}
      aria-label={t("You")}
      tabIndex={-1}
      aria-busy={pending || undefined}
    >
      <div className="message-content hyper-user-bubble" data-no-i18n>
        {text(row.text)}
      </div>
      <div className="hyper-input-meta">
          {row.delivery_state !== "workspace_registration" &&
            record(row.execution_settings).verification_strategy === "goal" && (
          <small className="hyper-goal-source" title={t("New workspace tasks will use Goal.")}>
            <Glyph name="goal" size={12} />Goal
          </small>
        )}
        {status && <small>{t(status)}</small>}
        {!pending && <MessageFooter message={asUserMessage(row)} />}
      </div>
    </div>
  );
}

export function CoordinatorSignature({
  model,
  provider,
  instant,
}: {
  model?: string;
  provider?: string;
  instant?: string;
}) {
  const t = useTranslation();
  return (
    <footer className="hyper-signature" data-no-i18n>
      <span className="hyper-signature-author">
        <Glyph name="tower" size={14} />
        HyperAgent
      </span>
      {model && (
        <span className="hyper-signature-model" title={model}>
          <span className="sr-only">{t("Recorded model")} </span>
          <bdi>{model.slice(model.indexOf("/") + 1)}</bdi>
          {provider && <> · <bdi>{provider}</bdi></>}
        </span>
      )}
      <MessageTime instant={instant} />
    </footer>
  );
}

export function CoordinationViewport({
  rows,
  data,
  sent,
  pending,
  earlier,
  sourceId,
  showLatest,
  children,
}: {
  rows: RecordValue[];
  data: unknown;
  sent: number;
  pending: boolean;
  earlier: boolean;
  sourceId?: string;
  showLatest: () => void;
  children: ReactNode;
}) {
  const t = useTranslation();
  const scroll = useConversationScroll(sent, data);
  const byId = new Map(rows.map((row) => [text(row.id), row]));
  const focused = useRef("");
  const source = sourceId && byId.has(sourceId) ? sourceId : "";
  useLayoutEffect(() => {
    if (!source) { focused.current = ""; return; }
    if (!scroll.area || focused.current === source) return;
    const target = Array.from(scroll.area.querySelectorAll<HTMLElement>(".hyper-input-message[data-message-id]"))
      .find(element => element.dataset.messageId === source);
    if (target) {
      scroll.jumpToMessage(source);
      target.focus({ preventScroll: true });
      focused.current = source;
    }
  }, [source, scroll.area, scroll.jumpToMessage]);
  const users = scroll.userIds.flatMap((id) => {
    const row = byId.get(id);
    return row ? [asUserMessage(row)] : [];
  });
  useLayoutEffect(() => {
    if (pending || sent) scroll.jumpToLatest();
  }, [pending, sent, scroll.jumpToLatest]);
  return (
    <div className={`message-viewport hyper-transcript${users.length > 1 ? " has-message-navigation" : ""}`}>
      <div
        ref={scroll.scrollRef}
        onScroll={scroll.onScroll}
        className="message-scroll hyper-message-scroll"
        role="log"
        aria-label={t("Message history")}
        aria-live="polite"
        tabIndex={0}
      >
        <div ref={scroll.contentRef} className="message-scroll-content">
          {children}
        </div>
      </div>
      {users.length > 1 && scroll.area && (
        <MessageNavigation
          messages={users}
          viewport={scroll.area}
          activeId={scroll.activeId}
          onJump={scroll.jumpToMessage}
        />
      )}
      {(scroll.away || earlier) && (
        <IconButton
          icon="down"
          label="Jump to latest"
          className="icon-button jump-latest"
          onClick={() => {
            if (earlier) showLatest();
            else scroll.jumpToLatest();
          }}
        />
      )}
    </div>
  );
}
