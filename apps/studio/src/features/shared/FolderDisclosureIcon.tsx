import { Glyph } from "../../../../../packages/design-system/ui";
import "./folder-disclosure.css";

export function FolderDisclosureIcon({ expanded }: { expanded: boolean }) {
  return (
    <span className="folder-disclosure-icon" data-expanded={expanded} aria-hidden="true">
      <Glyph name={expanded ? "folderOpen" : "folder"} size={15} />
      <Glyph name={expanded ? "caret" : "chevron"} size={11} weight="fill" />
    </span>
  );
}
