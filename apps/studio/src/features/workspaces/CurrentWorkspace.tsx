import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useCurrentSession, useQuery } from "../../state/queries";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import "./current-workspace.css";
import {
  useWorkspaceAvailability,
  directoryLabel,
} from "./use-workspace-availability";
import "./workspace-directory.css";

export function CurrentWorkspace({
  workspaces,
}: {
  workspaces: RecordValue[];
}) {
  const t = useTranslation();
  const { selectedSessionId, workspaceId } = useClient();
  const session = useCurrentSession();
  const sessionKnown =
    session.row.id === selectedSessionId &&
    Object.hasOwn(session.row, "workspace_id");
  const currentId = selectedSessionId
    ? sessionKnown
      ? text(session.row.workspace_id)
      : ""
    : workspaceId;
  const listed = workspaces.find((row) => row.id === currentId);
  const workspace = useQuery(
    "getWorkspace",
    { path: { workspace_id: currentId } },
    !!currentId && !listed?.root_path,
  );
  const current = workspace.row.id === currentId ? workspace.row : listed;
  const name = text(current?.name);
  const path = text(current?.root_path);
  const locations = useWorkspaceAvailability(
    currentId ? [{ id: currentId, version: current?.version }] : [],
  );
  const status = locations.availability[currentId];
  let label: string;
  if (selectedSessionId && !sessionKnown)
    label = t(
      session.error || session.loaded
        ? "Workspace unavailable"
        : "Loading workspace…",
    );
  else if (!currentId) label = t("No workspace");
  else if (current?.deleted_at) label = t("Workspace unavailable");
  else if (name && (name !== currentId || path)) label = name;
  else
    label = t(
      workspace.error || workspace.loaded
        ? "Workspace unavailable"
        : "Loading workspace…",
    );

  return (
    <div
      className="current-workspace"
      role="group"
      aria-label={t("Current workspace")}
      aria-description={path || undefined}
      data-tooltip={path || undefined}
      data-no-i18n
      data-desktop-drag-region
      tabIndex={path ? 0 : undefined}
    >
      <Glyph name="folder" size={16} />
      <span className="current-workspace-name" data-desktop-drag-region>
        {label}
      </span>
      {status && status !== "available" && (
        <span
          className="workspace-directory-badge"
          data-tooltip={t(directoryLabel(status))}
        >
          <Glyph name="warning" size={14} />
          <span>{t(directoryLabel(status))}</span>
        </span>
      )}
    </div>
  );
}
