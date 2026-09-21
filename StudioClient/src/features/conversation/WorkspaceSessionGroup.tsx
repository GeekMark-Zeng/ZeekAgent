import { useId, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";

export function WorkspaceSessionGroup({
  workspaceId,
  workspace,
  children,
}: {
  workspaceId: string;
  workspace?: RecordValue;
  children: ReactNode;
}) {
  const t = useTranslation();
  const headingId = useId();
  const resolved = useQuery(
    "getWorkspace",
    { path: { workspace_id: workspaceId } },
    !!workspaceId && (!workspace?.name || workspace.name === workspaceId),
  );
  const details =
    workspace?.name && workspace.name !== workspaceId
      ? workspace
      : resolved.row;
  const name = !workspaceId
    ? t("No workspace")
    : text(details.name) ||
      t(
        resolved.error || resolved.loaded
          ? "Workspace unavailable"
          : "Loading workspace…",
      );
  return (
    <section
      className="session-workspace-group"
      role="group"
      aria-labelledby={headingId}
    >
      <h3
        id={headingId}
        className="session-workspace-heading"
        title={text(details.root_path) || undefined}
        data-no-i18n
      >
        <Glyph name={workspaceId ? "folder" : "sessions"} size={15} />
        <span>{name}</span>
      </h3>
      {children}
    </section>
  );
}
