import { useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { number, records, text, type RecordValue } from "../../state/records";
import { Glyph, IconButton } from "../../ui";
import { useDialogPortal } from "../shared/overlay-suspension";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { DeleteConversationDialog } from "./DeleteConversationDialog";
import { compactRequirement } from "./RequirementText";
import { objectiveStatus } from "./objective-status";

type Props = {
  conversation: string;
  objective: string;
  epoch: string;
  newChat: () => void;
  openChat: (row: RecordValue) => void;
  openGoal: (id: string) => void;
  removed: (id: string) => void;
};

function ConversationGoals({ chat, current, unread, open }: {
  chat: string; current: string; unread: RecordValue[]; open: (id: string) => void;
}) {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperObjectives", { conversation_id: chat, limit: 20 });
  return <div className="hyper-session-goals" role="group" aria-label={t("Goals in this conversation")}>
    <PageMessage page={page} empty="No objectives yet." />
    {page.rows.map(row => {
      const id = text(row.id), title = text(row.title);
      const status = objectiveStatus(row, "history");
      const incoming = unread.some(group => group.objective_id === id);
      return <button key={id} type="button" aria-label={title}
        aria-description={incoming ? t(status.label) + " · " + t("Unread messages") : t(status.label)}
        aria-current={id === current || undefined} title={title} onClick={() => open(id)}>
        <Glyph name={status.icon === "chat" ? "goal" : status.icon} size={13} />
        <span data-no-i18n>{compactRequirement(title)}</span>
        {incoming && <i className="hyper-goal-unread" aria-hidden="true" />}
      </button>;
    })}
    <Pager page={page} />
  </div>;
}

export function ConversationNavigation({ conversation, objective, epoch, newChat, openChat, openGoal, removed }: Props) {
  const t = useTranslation();
  const page = useCoordinationPage("listHyperConversations", { limit: 30, include_activity: true });
  const [deleteTarget, setDeleteTarget] = useState<RecordValue>();
  return <nav className="hyper-session-nav" aria-label={t("HyperAgent conversations")}>
    <header><h2>{t("Conversations")}</h2>
      <IconButton icon="plus" label="New conversation" onClick={newChat} />
    </header>
    <div className="hyper-session-scroll">
      <PageMessage page={page} empty="No conversations yet." />
      {page.rows.map(row => {
        const id = text(row.id), title = text(row.topic || row.title), count = number(row.objective_count);
        const groups = records(row.unread);
        const unread = groups.length > 0;
        const active = id === conversation;
        const total = count === 0 ? t("Conversation") :
          count === 1 ? t("1 objective") : t("{count} objectives").replace("{count}", String(count));
        return <div key={id} className="hyper-session-entry">
          <div className="hyper-session-main" data-active={active}>
            <button type="button" className="hyper-session-row" aria-label={title}
              aria-current={active || undefined}
              aria-description={unread ? total + " · " + t("Unread messages") : total}
              onClick={() => openChat(row)}>
              <span className="hyper-session-icon"><Glyph name="chat" size={16} />
                {unread && <span className="hyper-session-unread" role="img" aria-label={t("Unread messages")} />}
              </span>
              <span><strong data-no-i18n title={title}>{compactRequirement(title)}</strong><small>{total}</small></span>
            </button>
            <IconButton icon="trash" label="Delete conversation" aria-label={t("Delete conversation") + " · " + title}
              className="hyper-session-delete" onClick={() => setDeleteTarget(row)} />
          </div>
          {active && count > 0 && (count > 1 || !objective) &&
            <ConversationGoals key={id} chat={id} current={objective} unread={groups} open={openGoal} />}
        </div>;
      })}
      <Pager page={page} />
    </div>
    {deleteTarget && <DeleteConversationDialog chat={deleteTarget} epoch={epoch}
      close={() => setDeleteTarget(undefined)} removed={removed} />}
  </nav>;
}

export function ConversationDrawer({ close, ...props }: Props & { close: () => void }) {
  const t = useTranslation();
  const panel = useRef<HTMLElement>(null);
  const portal = useDialogPortal(panel, close);
  return portal(<div className="modal-backdrop hyper-sessions-backdrop" onClick={event => {
    if (event.currentTarget === event.target) close();
  }}>
    <section ref={panel} className="hyper-sessions-drawer" role="dialog" aria-modal="true"
      aria-label={t("HyperAgent conversations")}>
      <IconButton icon="close" label="Close conversations" className="hyper-sessions-close" onClick={close} />
      <ConversationNavigation {...props} />
    </section>
  </div>);
}
