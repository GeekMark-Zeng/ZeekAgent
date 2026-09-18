import { useTranslation } from "../../i18n";
import { nameOf, text, type RecordValue } from "../../state/records";
import { MenuSelect } from "../shared/MenuSelect";

export function WorkspacePicker({
  value,
  workspaces,
  onChange,
}: {
  value: string;
  workspaces: RecordValue[];
  onChange: (id: string) => void;
}) {
  const t = useTranslation();
  return (
    <MenuSelect
      label="Workspace filter"
      value={value}
      icon="folder"
      className="workspace-picker"
      align="start"
      searchLabel="Search workspaces"
      options={[
        { value: "", label: t("All workspaces"), icon: "files" },
        ...workspaces.map((row) => ({
          value: text(row.id),
          label: nameOf(row),
          description: text(row.root_path),
        })),
      ]}
      onChange={onChange}
    />
  );
}
