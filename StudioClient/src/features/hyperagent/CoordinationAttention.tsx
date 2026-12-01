import { useContext, useEffect, useRef } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { record, text } from "../../state/records";
import { Glyph } from "../../ui";
import { AssignmentNavigation } from "./assignment-navigation";
import { Pager, useCoordinationPage } from "./CoordinationPage";
import { openNoticeWorkspace, type NoticeFocus } from "./NotificationInbox";

const titles: Record<string, string> = {
  approval: "Approval requested", question: "Question from the workspace", workspace_choice: "Choose a workspace",
  blocked: "Workspace needs attention",
};
function usePending(goal: string) {
  return useCoordinationPage("listHyperNotifications", { objective_id: goal, pending_only: true }, undefined, !!goal);
}

export function CoordinationAttention({ goal, openObjective, focusRequest }: {
  goal: string; openObjective: (id: string, focus: NoticeFocus) => void; focusRequest: number;
}) {
  const page = usePending(goal);
  const client = useClient();
  const t = useTranslation();
  const pending = page.rows.filter(row => row.state === "pending" && row.objective_id === goal && row.source);
  const panel = useRef<HTMLElement>(null);
  const handled = useRef(0);
  useEffect(() => {
    if (!focusRequest || focusRequest === handled.current || !panel.current) return;
    handled.current = focusRequest;
    panel.current.querySelector("button")?.focus();
    panel.current.scrollIntoView?.({ block: "nearest" });
  }, [focusRequest, pending.length]);
  if (page.error) return <p role="alert" className="hyper-read-error">{page.error.message}
    <button type="button" className="text-button" onClick={() => void page.reload().catch(() => {})}>
      {t("Retry")}
    </button>
  </p>;
  if (!pending.length && !page.previous) return null;
  return <section className="hyper-attention-list" ref={panel} aria-label={t("Needs your attention")}>
    <h3><Glyph name="warning" size={15} />{t("Needs your attention")}</h3>
    {pending.map(row => {
      const source = record(row.source);
      return <button key={text(row.id)} type="button" onClick={() => source.kind === "target"
        ? openObjective(goal, { kind: "target", id: text(source.id) })
        : openNoticeWorkspace(client, source)}>
        <span><small>{t(titles[text(row.purpose)])} · <span data-no-i18n>{text(source.workspace_name)}</span></small>
          <strong data-no-i18n>{text(source.label) || text(row.objective_title)}</strong></span>
        <Glyph name="right" size={13} />
      </button>;
    })}
    <Pager page={page} />
  </section>;
}

export function CoordinationBlocker({ goal }: { goal: string }) {
  const page = usePending(goal);
  const t = useTranslation();
  const nav = useContext(AssignmentNavigation);
  const pending = page.rows.filter(item => item.objective_id === goal && item.state === "pending" && item.source);
  const row = pending.find(item => item.purpose === "blocked" || item.purpose === "approval" || item.purpose === "question")
    ?? pending.find(item => item.purpose === "workspace_choice" && record(item.source).kind === "target");
  if (!row) return null;
  const source = record(row.source);
  return <section className="hyper-coordination-blocker">
    <Glyph name="warning" size={16} />
    <div><strong>{t(titles[text(row.purpose)])}</strong>
      <p data-no-i18n>{[text(source.workspace_name), text(source.label)].filter(Boolean).join(" · ")}</p>
      {nav && <button className="text-button" type="button" onClick={nav.attention}>
        {t("View pending action")} <Glyph name="right" size={13} /></button>}
    </div>
  </section>;
}
