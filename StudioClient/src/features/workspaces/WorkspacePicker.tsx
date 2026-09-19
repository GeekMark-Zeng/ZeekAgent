import { useTranslation } from "../../i18n";
import { nameOf, text, type RecordValue } from "../../state/records";
import { MenuSelect } from "../shared/MenuSelect";
import type { DirectoryStatus } from "../../bridge/workspace-directories";

export function WorkspacePicker({
  value,
  workspaces,
  onChange,
  availability = {},
  onOpen,
}: {
  value: string;
  workspaces: RecordValue[];
  onChange: (id: string) => void;
  availability?: Record<string, DirectoryStatus>;
  onOpen?: () => void;
}) {
  const t = useTranslation();
  const available = workspaces.filter(
    (row) =>
      !row.deleted_at &&
      !row.archived &&
      availability[text(row.id)] !== "missing",
  );
  const archived = workspaces.filter(
    (row) =>
      !row.deleted_at &&
      row.archived &&
      availability[text(row.id)] !== "missing",
  );
  const missing = workspaces.filter(
    (row) => !row.deleted_at && availability[text(row.id)] === "missing",
  );
  return (
    <MenuSelect
      label="Workspace filter"
      value={value}
      icon="folder"
      className={`workspace-picker ${availability[value] === "missing" ? "workspace-missing" : ""}`}
      align="start"
      searchLabel="Search workspaces"
      options={[
        { value: "", label: t("All workspaces"), icon: "files" },
        ...[...available, ...archived, ...missing].map((row) => ({
          value: text(row.id),
          label: nameOf(row),
          description: text(row.root_path),
          group:
            availability[text(row.id)] === "missing"
              ? t("Directory not found")
              : row.archived
                ? t("Archived workspaces")
                : undefined,
          disabled: availability[text(row.id)] === "missing",
        })),
      ]}
      onChange={onChange}
      onOpen={onOpen}
    />
  );
}
