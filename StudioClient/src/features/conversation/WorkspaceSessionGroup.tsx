import { useId, useState, type ReactNode } from "react";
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
  preferenceKey,
  children,
}: {
  workspaceId: string;
  workspace?: RecordValue;
  preferenceKey?: string;
  children: ReactNode;
}) {
  const t = useTranslation();
  const headingId = useId();
  const sessionsId = useId();
  const [expanded, setExpanded] = useState(() => {
    try {
      return !preferenceKey || localStorage.getItem(preferenceKey) !== "1";
    } catch {
      return true;
    }
  });
  function toggle() {
    setExpanded(!expanded);
    if (!preferenceKey) return;
    try {
      if (expanded) localStorage.setItem(preferenceKey, "1");
      else localStorage.removeItem(preferenceKey);
    } catch {
      // The disclosure still works if local storage is unavailable.
    }
  }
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
          <h3 id={headingId} className="session-workspace-identity">
            {workspaceId ? (
              <button
                type="button"
                className="session-workspace-toggle"
                aria-expanded={expanded}
                aria-controls={sessionsId}
                data-tooltip={identityTooltip}
                aria-describedby={identityTooltip ? "zeek-tooltip" : undefined}
                onClick={toggle}
              >
                <span className="workspace-disclosure-icon" aria-hidden="true">
                  <Glyph name={expanded ? "folderOpen" : "folder"} size={15} />
                  <Glyph
                    name={expanded ? "caret" : "chevron"}
                    size={11}
                    weight="fill"
                  />
                </span>
                <span className="workspace-disclosure-name">{name}</span>
              </button>
            ) : (
              <>
                <Glyph name="sessions" size={15} />
                <span className="workspace-disclosure-name">{name}</span>
              </>
            )}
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
      <div id={sessionsId} hidden={!expanded}>
        {children}
      </div>
    </section>
  );
}
