import { useCallback, useEffect, useMemo, type ReactNode } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { useConversationScroll } from "./use-conversation-scroll";
import { MessageNavigation } from "./MessageNavigation";
import {
  ConversationReference,
  type TranscriptSource,
} from "./ConversationReference";
import "./conversation-navigation.css";

export function ConversationViewport({
  messages,
  revision,
  data,
  onViewChange,
  registerViewSelect,
  source,
  sourceReady,
  children,
}: {
  messages: RecordValue[];
  revision: number;
  data: unknown;
  onViewChange: (id: string) => void;
  registerViewSelect?: (select: ((id: string) => void) | null) => void;
  source?: TranscriptSource;
  sourceReady?: boolean;
  children: (changeView: (id: string) => void) => ReactNode;
}) {
  const scroll = useConversationScroll(revision, data);
  const changeView = useCallback(
    (id: string) => {
      scroll.switchView(id);
      onViewChange(id);
    },
    [scroll.switchView, onViewChange],
  );
  useEffect(() => {
    registerViewSelect?.(changeView);
    return () => registerViewSelect?.(null);
  }, [changeView, registerViewSelect]);
  return (
    <TranscriptViewport scroll={scroll} messages={messages}>
      <Localized>{children(changeView)}</Localized>
      {source && <ConversationReference key={JSON.stringify(source)} source={source}
        ready={!!sourceReady} area={scroll.area} revision={revision} jumpToMessage={scroll.jumpToMessage} />}
    </TranscriptViewport>
  );
}

export function TranscriptViewport({ scroll, messages, role = "region", onShowLatest, children }: {
  scroll: ReturnType<typeof useConversationScroll>;
  messages: RecordValue[];
  role?: "region" | "log";
  onShowLatest?: () => void;
  children: ReactNode;
}) {
  const t = useTranslation();
  const users = useMemo(() => {
    if (!scroll.userIds.length) return [];
    const byId = new Map(messages.map((message) => [text(message.id), message]));
    return scroll.userIds.map((id) => byId.get(id))
      .filter((message): message is RecordValue => !!message);
  }, [messages, scroll.userIds]);
  // The scroll surface extends under the composer. Anchor previews to the visible area.
  const viewport = scroll.area?.parentElement;
  return (
    <div
      className={`message-viewport ${users.length ? "has-message-navigation" : ""}`}
    >
      <div
        className="message-scroll"
        ref={scroll.scrollRef}
        onScroll={scroll.onScroll}
        role={role}
        aria-label={t("Message history")}
        tabIndex={0}
      >
        <div className="message-scroll-content" ref={scroll.contentRef}>
          {children}
        </div>
      </div>
      {users.length > 0 && viewport && (
        <MessageNavigation
          messages={users}
          activeId={scroll.activeId}
          onJump={scroll.jumpToMessage}
          viewport={viewport}
        />
      )}
      {(scroll.away || onShowLatest) && (
        <IconButton
          icon="down"
          label="Jump to latest"
          className="icon-button jump-latest"
          onClick={onShowLatest || scroll.jumpToLatest}
        />
      )}
    </div>
  );
}
