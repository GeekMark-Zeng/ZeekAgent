import { useId } from "react";
import { useTranslation } from "../../i18n";
import { Glyph } from "../../ui";
import { TaskDetail } from "./WorkItemQueue";

export function AcceptanceOwner({ goal, task, label, title, showRole = false, open, onToggle }: {
  goal: string;
  task: string;
  label: string;
  title?: string;
  showRole?: boolean;
  open: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  const t = useTranslation();
  return (
    <div className="hyper-outcome-owner">
      <button type="button" aria-expanded={open} aria-controls={id} title={title} onClick={onToggle}>
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        <span data-no-i18n>{label}</span>
        {showRole && <small>{t("Acceptance owner")}</small>}
      </button>
      <div id={id}>{open && <TaskDetail row={{ id: task }} goal={goal} />}</div>
    </div>
  );
}
