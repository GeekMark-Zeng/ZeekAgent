import { useTranslation } from "../../../../../packages/design-system/i18n";
import { modelRecoveryMessage } from "../../../../../packages/client-core/model-recovery";
import { useClient } from "../../state/client-context";
import { record, text } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Pager, useCoordinationPage } from "./CoordinationPage";
import type { NoticeFocus } from "./coordination-notices";
import { openNoticeWorkspace } from "./workspace-navigation";

const titles: Record<string, string> = {
  approval: "Approval requested", question: "Question from the workspace", workspace_choice: "Choose a workspace",
  blocked: "Workspace needs attention",
};
function usePending(goal: string) {
  return useCoordinationPage("listHyperNotifications", { objective_id: goal, pending_only: true }, undefined, !!goal);
}

export function CoordinationAttention({ goal, openObjective }: {
  goal: string; openObjective: (id: string, focus: NoticeFocus) => void;
}) {
  const page = usePending(goal);
  const client = useClient();
  const t = useTranslation();
  const pending = page.rows.filter(row => row.state === "pending" && row.objective_id === goal && row.source);
  if (page.error) return <p role="alert" className="hyper-read-error">{page.error.message}
    <button type="button" className="text-button" onClick={() => void page.reload().catch(() => {})}>
      {t("Retry")}
    </button>
  </p>;
  if (!pending.length && !page.previous) return null;
  return <section className="hyper-attention-list" aria-label={t("Needs your attention")}>
    <h3><Glyph name="warning" size={15} />{t("Needs your attention")}</h3>
    {pending.map(row => {
      const source = record(row.source);
      const recovery = row.purpose === "blocked" && source.kind === "run" ? modelRecoveryMessage(source.label) : "";
      return <button key={text(row.id)} type="button" onClick={() => source.kind === "target"
        ? openObjective(goal, { kind: "target", id: text(source.id) })
        : openNoticeWorkspace(client, source)}>
        <span><small>{t(titles[text(row.purpose)])} · <span data-no-i18n>{text(source.workspace_name)}</span></small>
          <strong data-no-i18n>{recovery ? t(recovery) : text(source.label) || text(row.objective_title)}</strong></span>
        <Glyph name="right" size={13} />
      </button>;
    })}
    <Pager page={page} />
  </section>;
}
