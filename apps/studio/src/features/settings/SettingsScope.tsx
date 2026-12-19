import { bindTabIndicator } from "../../../../../packages/design-system/tab-indicator";
import { useEffect } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { nameOf, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { LoadMore } from "../shared/LoadMore";

export interface SettingsTarget {
  kind: "user" | "workspace";
  workspaceId: string;
}
export const userSettingsTarget: SettingsTarget = {
  kind: "user",
  workspaceId: "",
};

export function SettingsScope({
  target,
  onChange,
  preferredWorkspace = "",
  locked = false,
}: {
  target: SettingsTarget;
  onChange: (target: SettingsTarget) => void;
  preferredWorkspace?: string;
  locked?: boolean;
}) {
  const workspaces = useQuery("listWorkspaces");
  const selected = useQuery(
    "getWorkspace",
    {
      path: { workspace_id: target.workspaceId },
    },
    target.kind === "workspace" && !!target.workspaceId,
  );
  const t = useTranslation();
  const rows = [...workspaces.rows];
  if (selected.row.id && !rows.some((row) => row.id === selected.row.id))
    rows.push(selected.row);
  const options = rows
    .filter((row) => !row.archived && !row.deleted_at)
    .map((row) => ({
      value: text(row.id),
      label: nameOf(row),
      description: text(row.root_path),
      icon: "folder" as const,
    }));
  const defaultWorkspace = preferredWorkspace || text(options[0]?.value);
  useEffect(() => {
    if (target.kind === "workspace" && !target.workspaceId && !locked && defaultWorkspace)
      onChange({ kind: "workspace", workspaceId: defaultWorkspace });
  }, [target.kind, target.workspaceId, locked, defaultWorkspace, onChange]);
  return (
    <Localized>
      <div
        className="settings-scope-selector"
        data-tooltip={
          locked
            ? t("Save or discard changes before switching scope.")
            : undefined
        }
      >
        <div
          className="settings-scope-tabs"
          ref={bindTabIndicator}
          role="group"
          aria-label="Settings scope"
        >
          <button
            type="button"
            aria-pressed={target.kind === "user"}
            disabled={locked}
            onClick={() => onChange({ ...target, kind: "user" })}
          >
            User
          </button>
          <button
            type="button"
            aria-pressed={target.kind === "workspace"}
            disabled={locked}
            onClick={() =>
              onChange({
                kind: "workspace",
                workspaceId: target.workspaceId || defaultWorkspace,
              })
            }
          >
            Workspace
          </button>
        </div>
        {target.kind === "workspace" && (
          <>
            <MenuSelect
              label="Settings workspace"
              icon="folder"
              panelWidth={400}
              disabled={locked}
              value={target.workspaceId}
              triggerLabel={
                !target.workspaceId ? t("Select workspace") : undefined
              }
              options={options}
              searchLabel="Search workspaces"
              onChange={(workspaceId) =>
                onChange({
                  kind: "workspace",
                  workspaceId,
                })
              }
            />
            <LoadMore operation="listWorkspaces" data={workspaces.data} />
            {workspaces.error && (
              <p className="error-panel">{workspaces.error.message}</p>
            )}
          </>
        )}
      </div>
    </Localized>
  );
}

export function SettingsScopeHeading({ target }: { target: SettingsTarget }) {
  const workspace = useQuery(
    "getWorkspace",
    {
      path: { workspace_id: target.workspaceId },
    },
    target.kind === "workspace" && !!target.workspaceId,
  );
  const t = useTranslation();
  return (
    <div className="breadcrumb">
      <Glyph name={target.kind === "user" ? "users" : "folder"} size={16} />
      {target.kind === "user" ? (
        <strong>{t("User settings")}</strong>
      ) : (
        <>
          <strong data-no-i18n>
            {nameOf(workspace.row as RecordValue) || t("Select workspace")}
          </strong>
          <span className="slash">/</span>
          <strong>{t("Workspace settings")}</strong>
        </>
      )}
    </div>
  );
}
