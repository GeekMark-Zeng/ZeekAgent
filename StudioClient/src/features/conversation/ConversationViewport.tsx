import { useCallback, useEffect, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import { IconButton } from "../../ui";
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
  const t = useTranslation();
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
  const byId = new Map(messages.map((message) => [text(message.id), message]));
  const users = scroll.userIds
    .map((id) => byId.get(id))
    .filter((message): message is RecordValue => !!message);
  return (
    <div
      className={`message-viewport ${users.length ? "has-message-navigation" : ""}`}
    >
      <div
        className="message-scroll"
        ref={scroll.scrollRef}
        onScroll={scroll.onScroll}
        role="region"
        aria-label={t("Message history")}
        tabIndex={0}
      >
        <div className="message-scroll-content" ref={scroll.contentRef}>
          <Localized>{children(changeView)}</Localized>
          {source && (
            <ConversationReference
              key={JSON.stringify(source)}
              source={source}
              ready={!!sourceReady}
              area={scroll.area}
              revision={revision}
              jumpToMessage={scroll.jumpToMessage}
            />
          )}
        </div>
      </div>
      {users.length > 0 && scroll.area && (
        <MessageNavigation
          messages={users}
          activeId={scroll.activeId}
          onJump={scroll.jumpToMessage}
          viewport={scroll.area}
        />
      )}
      {scroll.away && (
        <IconButton
          icon="down"
          label="Jump to latest"
          className="icon-button jump-latest"
          onClick={scroll.jumpToLatest}
        />
      )}
    </div>
  );
}
