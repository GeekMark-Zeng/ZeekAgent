import { useTranslation } from "../../i18n";
import { nameOf, text, type RecordValue } from "../../state/records";
import { MenuSelect } from "../shared/MenuSelect";
import {
  directoryLabel,
  type DirectoryStatus,
} from "./use-workspace-availability";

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
  const unavailable = (id: string) =>
    !!availability[id] && availability[id] !== "available";
  const available = workspaces.filter(
    (row) => !row.deleted_at && !row.archived && !unavailable(text(row.id)),
  );
  const archived = workspaces.filter(
    (row) => !row.deleted_at && row.archived && !unavailable(text(row.id)),
  );
  const missing = workspaces.filter(
    (row) => !row.deleted_at && unavailable(text(row.id)),
  );
  return (
    <MenuSelect
      label="Workspace filter"
      value={value}
      icon="folder"
      className={`workspace-picker ${unavailable(value) ? "workspace-missing" : ""}`}
      align="start"
      searchLabel="Search workspaces"
      options={[
        { value: "", label: t("All workspaces"), icon: "files" },
        ...[...available, ...archived, ...missing].map((row) => ({
          value: text(row.id),
          label: nameOf(row),
          description: text(row.root_path),
          group: unavailable(text(row.id))
            ? t(directoryLabel(availability[text(row.id)]))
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
