import { useId, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Glyph, IconButton } from "../../ui";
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
  const { openAction } = useClient();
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
      <div className="session-workspace-heading" data-no-i18n>
        <h3
          id={headingId}
          className="session-workspace-identity"
          data-tooltip={text(details.root_path) || undefined}
          aria-label={name}
          aria-describedby={details.root_path ? "zeek-tooltip" : undefined}
          tabIndex={details.root_path ? 0 : undefined}
        >
          <Glyph name={workspaceId ? "folder" : "sessions"} size={15} />
          <span>{name}</span>
        </h3>
        <span className="session-workspace-status">
          {status && status !== "available" && (
            <span
              className="workspace-directory-badge"
              data-tooltip={t(directoryLabel(status))}
              aria-label={t(directoryLabel(status))}
              aria-describedby="zeek-tooltip"
              tabIndex={0}
            >
              <Glyph name="warning" size={14} />
            </span>
          )}
        </span>
        {workspaceId && (
          <IconButton
            className="icon-button session-workspace-manage"
            icon="settings"
            label="Manage workspaces"
            onClick={() => openAction({ operation: "listWorkspaces" })}
          />
        )}
      </div>
      {children}
    </section>
  );
}
