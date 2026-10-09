import { useId, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { WorkspaceActions } from "../workspaces/WorkspaceActions";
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
  const identityTooltip = workspaceId
    ? [name, text(details.root_path)].filter(Boolean).join("\n")
    : undefined;
  return (
    <section
      className="session-workspace-group"
      role="group"
      aria-labelledby={headingId}
    >
      <div className="session-workspace-heading" data-no-i18n>
        <div className="session-workspace-label">
          <h3
            id={headingId}
            className="session-workspace-identity"
            data-tooltip={identityTooltip}
            aria-label={name}
            aria-describedby={identityTooltip ? "zeek-tooltip" : undefined}
            tabIndex={identityTooltip ? 0 : undefined}
          >
            <Glyph name={workspaceId ? "folder" : "sessions"} size={15} />
            <span>{name}</span>
          </h3>
          {status && status !== "available" && (
            <span
              className="workspace-directory-badge"
              data-tooltip={t(directoryLabel(status))}
              aria-label={t(directoryLabel(status))}
              aria-describedby="zeek-tooltip"
              tabIndex={0}
            >
              <Glyph name="warning" size={13} />
            </span>
          )}
        </div>
        {workspaceId && (
          <WorkspaceActions
            className="session-workspace-actions"
            workspace={{ ...details, id: workspaceId }}
          />
        )}
      </div>
      {children}
    </section>
  );
}
