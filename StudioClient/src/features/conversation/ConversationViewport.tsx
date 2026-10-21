import { useCallback, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { useConversationScroll } from "./use-conversation-scroll";
import { MessageNavigation } from "./MessageNavigation";
import "./conversation-navigation.css";

export function ConversationViewport({
  messages,
  revision,
  data,
  onViewChange,
  children,
}: {
  messages: RecordValue[];
  revision: number;
  data: unknown;
  onViewChange: (id: string) => void;
  children: (changeView: (id: string, channel?: string) => void) => ReactNode;
}) {
  const t = useTranslation();
  const scroll = useConversationScroll(revision, data);
  const changeView = useCallback(
    (id: string, channel?: string) => {
      scroll.switchView(channel ? `${id}:${channel}` : id, !channel);
      onViewChange(id);
    },
    [scroll.switchView, onViewChange],
  );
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
        <button
          type="button"
          className="jump-latest"
          onClick={scroll.jumpToLatest}
        >
          <Glyph name="down" size={15} />
          {t("Jump to latest")}
        </button>
      )}
    </div>
  );
}
