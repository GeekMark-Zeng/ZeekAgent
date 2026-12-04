import { useLayoutEffect, useRef, type ReactNode } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import { record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { ConversationMessage } from "../conversation/ConversationMessage";
import { TranscriptViewport } from "../conversation/ConversationViewport";
import { MessageFooter, MessageTime } from "../conversation/MessageFooter";
import { useConversationScroll } from "../conversation/use-conversation-scroll";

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
  return (
    <ConversationMessage
      as="div"
      author="user"
      role="group"
      aria-label={t("You")}
      aria-busy={pending || undefined}
      data-message-id={pending ? undefined : text(row.id)}
      footer={
        <MessageFooter message={asUserMessage(row)} pending={pending}>
          {row.delivery_state !== "workspace_registration" &&
            record(row.execution_settings).verification_strategy === "goal" && (
              <small className="hyper-goal-source" title={t("New workspace tasks will use Goal.")}>
                <Glyph name="goal" size={12} />
                Goal
              </small>
            )}
          {status && <span>{t(status)}</span>}
        </MessageFooter>
      }
    >
      {source ? (
        <div className="markdown-body" translate="no" data-no-i18n>
          <p className="message-source-excerpt">{text(row.text)}</p>
        </div>
      ) : (
        <MarkdownMessage text={text(row.text)} />
      )}
    </ConversationMessage>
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
    <footer className="message-footer hyper-signature" data-no-i18n>
      <span className="hyper-signature-author">
        <Glyph name="tower" size={14} />
        HyperAgent
      </span>
      {model && (
        <span className="hyper-signature-model" title={model}>
          <span className="sr-only">{t("Recorded model")} </span>
          <bdi>{model.slice(model.indexOf("/") + 1)}</bdi>
          {provider && (
            <>
              {" "}
              · <bdi>{provider}</bdi>
            </>
          )}
        </span>
      )}
      <MessageTime instant={instant} />
    </footer>
  );
}

export function CoordinatorReply({ id, instant, children }: {
  id: string; instant: string; children: ReactNode;
}) {
  return <ConversationMessage author="assistant" className="hyper-message" data-message-id={id}
    footer={<CoordinatorSignature instant={instant} />}>
    {children}
  </ConversationMessage>;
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
  const scroll = useConversationScroll(sent, data);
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
  return (
    <TranscriptViewport
      scroll={scroll}
      messages={rows.map(asUserMessage)}
      role="log"
      onShowLatest={earlier ? showLatest : undefined}
    >
      {children}
    </TranscriptViewport>
  );
}
