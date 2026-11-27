import { useRef } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../i18n";
import { number, text, type RecordValue } from "../../state/records";
import { Glyph, IconButton } from "../../ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { compactRequirement } from "./RequirementText";
import { objectiveStatus } from "./objective-status";

type Props = {
  conversation: string;
  objective: string;
  newChat: () => void;
  openChat: (row: RecordValue) => void;
  openGoal: (id: string) => void;
};

function ConversationGoals({ chat, current, open }: { chat: string; current: string; open: (id: string) => void }) {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperObjectives", { conversation_id: chat, limit: 20 });
  return <div className="hyper-session-goals" role="group" aria-label={t("Goals in this conversation")}>
    <PageMessage page={page} empty="No objectives yet." />
    {page.rows.map(row => {
      const id = text(row.id), title = text(row.title);
      const status = objectiveStatus(row, "history");
      return <button key={id} type="button" aria-label={title} aria-description={t(status.label)}
        aria-current={id === current || undefined} title={title} onClick={() => open(id)}>
        <Glyph name={status.icon === "chat" ? "goal" : status.icon} size={13} />
        <span data-no-i18n>{compactRequirement(title)}</span>
      </button>;
    })}
    <Pager page={page} />
  </div>;
}

export function ConversationNavigation({ conversation, objective, newChat, openChat, openGoal }: Props) {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperConversations", { limit: 30 });
  return <nav className="hyper-session-nav" aria-label={t("HyperAgent conversations")}>
    <header><h2>{t("Conversations")}</h2>
      <IconButton icon="plus" label="New conversation" onClick={newChat} />
    </header>
    <div className="hyper-session-scroll">
      <PageMessage page={page} empty="No conversations yet." />
      {page.rows.map(row => {
        const id = text(row.id), title = text(row.title), count = number(row.objective_count);
        const active = id === conversation;
        const total = count === 0 ? t("Conversation") :
          count === 1 ? t("1 objective") : t("{count} objectives").replace("{count}", String(count));
        return <div key={id} className="hyper-session-entry">
          <button type="button" className="hyper-session-row" aria-label={title}
            aria-current={active || undefined} aria-description={total} onClick={() => openChat(row)}>
            <Glyph name="chat" size={16} />
            <span><strong data-no-i18n title={title}>{compactRequirement(title)}</strong><small>{total}</small></span>
          </button>
          {active && count > 0 && (count > 1 || !objective) &&
            <ConversationGoals key={id} chat={id} current={objective} open={openGoal} />}
        </div>;
      })}
      <Pager page={page} />
    </div>
  </nav>;
}

export function ConversationDrawer({ close, ...props }: Props & { close: () => void }) {
  const t = useTranslation();
  const panel = useRef<HTMLElement>(null);
  useModalFocus(panel, close);
  return createPortal(<div className="modal-backdrop hyper-sessions-backdrop" onClick={event => {
    if (event.currentTarget === event.target) close();
  }}>
    <section ref={panel} className="hyper-sessions-drawer" role="dialog" aria-modal="true"
      aria-label={t("HyperAgent conversations")}>
      <IconButton icon="close" label="Close conversations" className="hyper-sessions-close" onClick={close} />
      <ConversationNavigation {...props} />
    </section>
  </div>, document.querySelector(".app") ?? document.body);
}
