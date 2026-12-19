import { createContext, useContext, useLayoutEffect, useRef, type ComponentProps, type ReactNode } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { ConversationMessage } from "../conversation/ConversationMessage";
import { MessageTime } from "../conversation/MessageFooter";
import { TranscriptViewport } from "../conversation/ConversationViewport";
import { useConversationScroll } from "../conversation/use-conversation-scroll";
import { CopyTextButton } from "../shared/CopyTextButton";
import { QuoteActionsContext, QuotePreview, readMessageQuote, useQuoteMenu, type MessageQuote } from "./ConversationQuotes";

const TimeDividers = createContext<ReadonlyMap<string, string>>(new Map());
export const TranscriptArea = createContext<HTMLDivElement | null>(null);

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
  source = false,
}: {
  row: RecordValue;
  status: string;
  pending?: boolean;
  source?: boolean;
}) {
  const t = useTranslation();
  const goal = row.delivery_state !== "workspace_registration" &&
    record(row.execution_settings).verification_strategy === "goal";
  return (
    <HyperMessage
      as="div"
      author="user"
      role="group"
      aria-label={t("You")}
      aria-busy={pending || undefined}
      messageId={pending ? undefined : text(row.id)}
      quoted={readMessageQuote(row.reply_to)}
      footer={
        <footer className="message-footer hyper-user-actions">
          {!pending && <CopyTextButton content={text(row.text)} label="Copy message" />}
          {goal && (
              <small className="hyper-goal-source" title={t("New workspace tasks will use Goal.")}>
                <Glyph name="goal" size={12} />
                Goal
              </small>
            )}
          {status && <span>{t(status)}</span>}
          {!pending && <MessageTime instant={text(row.created_at)} />}
        </footer>
      }
    >
      {source ? (
        <div className="markdown-body" translate="no" data-no-i18n>
          <p className="message-source-excerpt">{text(row.text)}</p>
        </div>
      ) : (
        <MarkdownMessage text={text(row.text)} />
      )}
    </HyperMessage>
  );
}

function TimeDivider({ instant }: { instant: string }) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const date = new Date(instant);
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  const label = date.toLocaleString(preferences.language, {
    ...(sameDay ? {} : { month: "short", day: "numeric",
      ...(date.getFullYear() !== today.getFullYear() ? { year: "numeric" } : {}) }),
    hour: "2-digit", minute: "2-digit",
  });
  return <time className="hyper-chat-time" dateTime={instant} data-no-i18n
    title={date.toLocaleString(preferences.language)}>{sameDay ? `${t("Today")} ${label}` : label}</time>;
}

export function HyperMessage({ messageId, sentAt, quoted, quotable = true, children, ...props }:
  ComponentProps<typeof ConversationMessage> & {
    messageId?: string; sentAt?: string; quoted?: MessageQuote; quotable?: boolean;
  }) {
  const dividers = useContext(TimeDividers);
  const actions = useContext(QuoteActionsContext);
  const instant = messageId && dividers.get(messageId);
  return (
    <>
      {instant && <TimeDivider instant={instant} />}
      <ConversationMessage {...props} data-message-id={messageId || undefined}
        footer={props.footer ?? (sentAt && !props["aria-busy"] && (
          <footer className="message-footer"><MessageTime instant={sentAt} /></footer>
        ))}
        onContextMenu={event => {
          if (quotable && actions?.offer(event.currentTarget, { x: event.clientX, y: event.clientY }))
            event.preventDefault();
        }}
        onKeyDown={event => {
          if (!quotable || event.key !== "ContextMenu" && (event.key !== "F10" || !event.shiftKey)) return;
          const bounds = event.currentTarget.getBoundingClientRect();
          if (actions?.offer(event.currentTarget, { x: bounds.left, y: bounds.bottom })) event.preventDefault();
        }}>
        {quoted && <QuotePreview quote={quoted} pending={props["aria-busy"] === true} />}
        {children}
      </ConversationMessage>
    </>
  );
}

export function CoordinatorReply({ id, sentAt, children }: {
  id: string; sentAt?: string; children: ReactNode;
}) {
  return <HyperMessage author="assistant" className="hyper-message" aria-label="HyperAgent" messageId={id}
    sentAt={sentAt}>
    {children}
  </HyperMessage>;
}

export function CoordinationViewport({
  rows,
  data,
  sent,
  pending,
  sourceId,
  dividers,
  onQuote,
  onJumpQuote,
  onUnavailableQuote,
  resolveQuoteAnchor,
  quoteJump,
  unreadJump,
  findOlderQuote,
  navigateMessages = true,
  children,
}: {
  rows: RecordValue[];
  data: unknown;
  sent: number;
  pending: boolean;
  sourceId?: string;
  dividers?: ReadonlyMap<string, string>;
  onQuote?: (quote: MessageQuote) => void;
  onJumpQuote?: (quote: MessageQuote) => void;
  onUnavailableQuote?: () => void;
  resolveQuoteAnchor?: (id: string) => string;
  quoteJump?: MessageQuote;
  unreadJump?: { message_id: string };
  findOlderQuote?: (message: string) => boolean;
  navigateMessages?: boolean;
  children: ReactNode;
}) {
  const scroll = useConversationScroll(sent, data, navigateMessages);
  const { offer, popup } = useQuoteMenu(onQuote);
  const requested = quoteJump ?? unreadJump;
  const handled = useRef<{ message_id: string } | undefined>(undefined);
  const focused = useRef("");
  const source = sourceId && rows.some((row) => row.id === sourceId) ? sourceId : "";
  useLayoutEffect(() => {
    if (!source) {
      focused.current = "";
      return;
    }
    if (!scroll.area || focused.current === source) return;
    const target = Array.from(
      scroll.area.querySelectorAll<HTMLElement>(".message.user[data-message-id]"),
    ).find((element) => element.dataset.messageId === source);
    if (target) {
      scroll.jumpToMessage(source, true);
      target.focus({ preventScroll: true });
      focused.current = source;
    }
  }, [source, scroll.area, scroll.jumpToMessage]);
  useLayoutEffect(() => {
    if (!sourceId && (pending || sent)) scroll.jumpToLatest();
  }, [pending, sent, sourceId, scroll.jumpToLatest]);
  useLayoutEffect(() => {
    if (!requested || !scroll.area || handled.current === requested) return;
    const anchor = resolveQuoteAnchor?.(requested.message_id) ?? requested.message_id;
    const target = [...scroll.area.querySelectorAll<HTMLElement>(".message[data-message-id]")]
      .find(element => element.dataset.messageId === anchor);
    if (target) {
      handled.current = requested;
      scroll.jumpToMessage(anchor, true);
      target.focus({ preventScroll: true });
    } else if (!findOlderQuote?.(requested.message_id)) {
      handled.current = requested;
      if (quoteJump) onUnavailableQuote?.();
    }
  }, [requested, quoteJump, data, scroll.area, scroll.jumpToMessage, findOlderQuote,
    onUnavailableQuote, resolveQuoteAnchor]);
  return (
    <QuoteActionsContext.Provider value={{ offer, jump: quote => onJumpQuote?.(quote) }}>
      <TranscriptViewport scroll={scroll} messages={navigateMessages ? rows.map(asUserMessage) : []} role="log">
        <TranscriptArea.Provider value={scroll.area}>
          {dividers ? <TimeDividers.Provider value={dividers}>{children}</TimeDividers.Provider> : children}
        </TranscriptArea.Provider>
      </TranscriptViewport>
      {popup}
    </QuoteActionsContext.Provider>
  );
}
