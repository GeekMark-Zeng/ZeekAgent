import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import "./workspace-instruction.css";

export function WorkspaceInstruction({ value }: { value: string }) {
  const t = useTranslation();
  const newline = value.indexOf("\n");
  const body = newline < 0 ? "" : value.slice(newline + 1);
  return (
    <div className="workspace-instruction">
      <MarkdownMessage text={newline < 0 ? value : value.slice(0, newline)} />
      {body && (
        <details className="hyper-instruction-body">
          <summary>{t("Instruction details")}</summary>
          <div data-no-i18n>{body}</div>
        </details>
      )}
    </div>
  );
}
