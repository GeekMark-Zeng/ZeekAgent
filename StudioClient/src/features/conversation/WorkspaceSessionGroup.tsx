import { useId, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import {
  useWorkspaceAvailability,
  directoryLabel,
} from "../workspaces/use-workspace-availability";
import "../workspaces/workspace-directory.css";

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
  const locations = useWorkspaceAvailability(
    workspaceId ? [{ id: workspaceId, version: details.version }] : [],
  );
  const status = locations.availability[workspaceId];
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
        {status && status !== "available" && (
          <span
            className="workspace-directory-badge"
            data-tooltip={t(directoryLabel(status))}
            aria-label={t(directoryLabel(status))}
          >
            <Glyph name="warning" size={14} />
          </span>
        )}
      </h3>
      {children}
    </section>
  );
}
