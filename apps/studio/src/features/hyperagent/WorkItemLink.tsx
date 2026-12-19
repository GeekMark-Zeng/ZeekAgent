import { useId } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph } from "../../../../../packages/design-system/ui";
import { TaskDetail } from "./WorkItemQueue";

export function WorkItemLink({ goal, task, label, title, role, open, onToggle }: {
  goal: string;
  task: string;
  label: string;
  title?: string;
  role?: "Acceptance owner" | "Previous owner" | "Receiving owner"
    | "Previous supplier" | "File supplier" | "File recipient";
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
        {role && <small>{t(role)}</small>}
      </button>
      <div id={id}>{open && <TaskDetail row={{ id: task }} goal={goal} />}</div>
    </div>
  );
}
