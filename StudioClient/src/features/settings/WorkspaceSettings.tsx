import { useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { nameOf, text, versionHeaders } from "../../state/records";
import { Button, Field, IconButton } from "../../ui";
import { DataView } from "../shared/DataView";
import { OperationMenu } from "../shared/OperationMenu";
import { Localized } from "../../i18n";
export function WorkspaceSettings() {
  const { workspaceId, openAction } = useClient();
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
  return (
    <Localized>
      <section>
        <div className="schema-heading">
          <h3>Workspaces</h3>
          <Button
            icon="settings"
            onClick={() => openAction({ operation: "listWorkspaces" })}
          >
            Manage workspaces
          </Button>
          <Button
            icon="plus"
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
        <Field label="Workspace">
          <select value={id} onChange={(e) => setSelected(e.target.value)}>
            <option value="">Choose a workspace</option>
            {workspaces.rows.map((row) => (
              <option key={text(row.id)} value={text(row.id)}>
                {nameOf(row)}
              </option>
            ))}
          </select>
        </Field>
        {id && (
          <>
            <div className="setting-row">
              <div>
                <strong>{nameOf(workspace.row)}</strong>
                <p>{text(workspace.row.root_path)}</p>
              </div>
              <IconButton
                icon="edit"
                label="Rename workspace"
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
              />
            </div>
            <div className="actions">
              <Button
                primary
                icon="settings"
                onClick={() =>
                  openAction({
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
              >
                Edit workspace configuration
              </Button>
              <Button
                icon="download"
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
                onClick={() =>
                  openAction({
                    operation: "importWorkspace",
                    options: { path: { workspace_id: id } },
                  })
                }
              >
                Import workspace
              </Button>
              <OperationMenu
                groups={["Workspaces"]}
                scope={{ workspace_id: id }}
              />
            </div>
            <p className="muted small">
              Only changed workspace fields are submitted. Effective settings
              include inherited service values.
            </p>
            <details open>
              <summary>Effective configuration</summary>
              <DataView value={configuration.row.effective} />
            </details>
            <details>
              <summary>Configuration sources</summary>
              <DataView value={configuration.row.source_layers} />
            </details>
            <DataView value={configuration.row.diagnostics} />
          </>
        )}
      </section>
    </Localized>
  );
}
