import { useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { nameOf, text, versionHeaders } from "../../../../../packages/client-core/records";
import { Button, Field, Badge } from "../../../../../packages/design-system/ui";
import { OperationMenu } from "../shared/OperationMenu";
import { MenuSelect } from "../shared/MenuSelect";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { WorkspaceSummary } from "./WorkspaceSummary";

export function WorkspaceSettings({
  onConfigure,
  configureDisabled = false,
}: {
  onConfigure?: (id: string) => void;
  configureDisabled?: boolean;
}) {
  const { workspaceId, openAction } = useClient();
  const t = useTranslation();
  const workspaces = useQuery("listWorkspaces");
  const [selected, setSelected] = useState(workspaceId);
  const id = selected || text(workspaces.rows[0]?.id);
  const workspace = useQuery(
    "getWorkspace",
    { path: { workspace_id: id } },
    !!id,
  );
  const configuration = useQuery(
    "getWorkspaceConfiguration",
    { path: { workspace_id: id } },
    !!id,
  );
  const options = workspaces.rows.map((row) => ({
    value: text(row.id),
    label: nameOf(row),
    description: text(row.root_path),
  }));
  if (id && !options.some((option) => option.value === id))
    options.push({
      value: id,
      label: nameOf(workspace.row) || t("Selected workspace"),
      description: text(workspace.row.root_path),
    });
  const inventoryReady = workspaces.loaded && !workspaces.error;
  const workspaceReady = inventoryReady && workspace.loaded && !workspace.error;
  return (
    <Localized>
      <section className="workspace-settings">
        <section className="settings-section-card">
          <div className="settings-section-heading">
            <div>
              <h3>Workspaces</h3>
              <p className="settings-section-description">
                Choose a project to review its defaults and configuration.
              </p>
            </div>
            <div className="settings-action-row">
              <Button
                primary
                icon="plus"
                iconOnly={false}
                onClick={() =>
                  openAction({
                    operation: "createWorkspace",
                    onSuccess: (row) => setSelected(text(row.id)),
                  })
                }
              >
                Add workspace
              </Button>
            </div>
          </div>
          {workspaces.error ? (
            <QueryError
              error={workspaces.error}
              retry="Retry workspaces"
              onRetry={workspaces.reload}
            />
          ) : !workspaces.loaded ? (
            <p className="muted" role="status">
              Loading workspaces...
            </p>
          ) : !id ? (
            <div className="settings-empty-state">
              <strong>No workspaces yet</strong>
              <p>Add a workspace to manage project defaults here.</p>
            </div>
          ) : (
            <Field label="Workspace">
              <MenuSelect
                label="Workspace"
                value={id}
                onChange={setSelected}
                options={options}
                icon="folder"
                searchLabel="Search workspaces"
                panelWidth="trigger"
                className="settings-picker"
              />
            </Field>
          )}
        </section>
        {inventoryReady && !!id && (
          <>
            {workspace.error ? (
              <QueryError
                error={workspace.error}
                retry="Retry workspace"
                onRetry={workspace.reload}
              />
            ) : !workspace.loaded ? (
              <p className="muted" role="status">
                Loading workspace details...
              </p>
            ) : (
              <section className="settings-section-card">
                <div className="settings-section-heading">
                  <div className="workspace-settings-identity">
                    <h3 data-no-i18n>{nameOf(workspace.row)}</h3>
                    <p className="settings-section-description" data-no-i18n>
                      {text(workspace.row.root_path)}
                    </p>
                  </div>
                  <div className="settings-action-row">
                    {workspace.row.archived === true && <Badge>Archived</Badge>}
                    <Button
                      icon="edit"
                      iconOnly={false}
                      onClick={() =>
                        openAction({
                          operation: "patchWorkspace",
                          options: {
                            path: { workspace_id: id },
                            headers: versionHeaders(
                              workspace.row,
                              workspace.response?.headers.etag,
                            ),
                          },
                          initial: { name: workspace.row.name },
                        })
                      }
                    >
                      Rename workspace
                    </Button>
                    <OperationMenu
                      groups={["Workspaces"]}
                      scope={{ workspace_id: id }}
                    />
                  </div>
                </div>
                <div className="settings-action-row">
                  <Button
                    icon="download"
                    iconOnly={false}
                    onClick={() =>
                      openAction({
                        operation: "exportWorkspace",
                        options: { path: { workspace_id: id } },
                      })
                    }
                  >
                    Export workspace
                  </Button>
                  <Button
                    icon="upload"
                    iconOnly={false}
                    onClick={() =>
                      openAction({
                        operation: "importWorkspace",
                        options: { path: { workspace_id: id } },
                      })
                    }
                  >
                    Import workspace
                  </Button>
                </div>
              </section>
            )}
            {workspaceReady &&
              (configuration.error ? (
                <QueryError
                  error={configuration.error}
                  retry="Retry configuration"
                  onRetry={configuration.reload}
                />
              ) : !configuration.loaded ? (
                <p className="muted" role="status">
                  Loading workspace configuration...
                </p>
              ) : (
                <WorkspaceSummary
                  workspaceId={id}
                  editDisabled={configureDisabled}
                  configuration={configuration.row}
                  onEdit={() =>
                    onConfigure
                      ? onConfigure(id)
                      : openAction({
                          operation: "patchWorkspaceConfiguration",
                          title: "Workspace overrides",
                          options: {
                            path: { workspace_id: id },
                            headers: versionHeaders(
                              configuration.row,
                              configuration.response?.headers.etag,
                            ),
                          },
                          initial: {},
                        })
                  }
                />
              ))}
          </>
        )}
      </section>
    </Localized>
  );
}

function QueryError({
  error,
  retry,
  onRetry,
}: {
  error: Error;
  retry: string;
  onRetry: () => Promise<unknown>;
}) {
  return (
    <div className="settings-query-error">
      <p className="error-panel" role="alert" data-no-i18n>
        {error.message}
      </p>
      <Button
        icon="refresh"
        iconOnly={false}
        onClick={() => void onRetry().catch(() => {})}
      >
        {retry}
      </Button>
    </div>
  );
}
