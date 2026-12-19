import { useId, useRef, useState } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { useDialogPortal } from "./overlay-suspension";
import "./workspace-instruction.css";

export function instructionHeading(value: string) {
  const end = value.indexOf("\n");
  return (end < 0 ? value : value.slice(0, end)).trimEnd();
}

function InstructionDialog({ value, close }: { value: string; close: () => void }) {
  const panel = useRef<HTMLElement>(null);
  const title = useId();
  const t = useTranslation();
  const portal = useDialogPortal(panel, close);
  const heading = instructionHeading(value);
  return portal(
    <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) close(); }}>
      <section ref={panel} className="modal dispatch-details-dialog" role="dialog" aria-modal="true"
        aria-labelledby={title}>
        <header>
          <h2 id={title}>{t("Assignment details")}</h2>
          <IconButton icon="close" label="Close" onClick={close} />
        </header>
        <div className="modal-content">
          <h3>{t("Workspace task")}</h3>
          <p className="dispatch-instruction-text" data-no-i18n>{heading || value}</p>
          {!!heading && !!value.slice(heading.length).trim() && <details>
            <summary tabIndex={0}>{t("Original execution instructions")}</summary>
            <pre data-no-i18n>{value}</pre>
          </details>}
        </div>
      </section>
    </div>,
  );
}

export function AssignmentDetails({ value }: { value: string }) {
  const [open, setOpen] = useState(false);
  const t = useTranslation();
  return (
    <>
      <button type="button" className="dispatch-details-link" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <Glyph name="checklist" size={13} />{t("Assignment details")}
      </button>
      {open && <InstructionDialog value={value} close={() => setOpen(false)} />}
    </>
  );
}

export function WorkspaceInstruction({ value }: { value: string }) {
  const heading = instructionHeading(value);
  return <div className="workspace-instruction">
    <MarkdownMessage text={heading || value} />
    {!!heading && !!value.slice(heading.length).trim() && <AssignmentDetails value={value} />}
  </div>;
}
