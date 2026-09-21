import { useEffect, useState } from "react";
import { AppearanceSettings } from "../../AppearanceSettings";
import { Button, Glyph, SectionTitle, Tabs } from "../../ui";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { SchemaFields } from "../shared/SchemaFields";
import { useQuery } from "../../state/queries";
import {
  editableValues,
  getOperation,
  validateBody,
  resolveSchema,
} from "../../contracts/schema-tools";
import { record, versionHeaders, type RecordValue } from "../../state/records";
import { ProviderSettings } from "../providers/ProviderSettings";
import { ModelAssignments } from "./ModelAssignments";
import { MemorySettings } from "./MemorySettings";
import { WorkspaceSettings } from "./WorkspaceSettings";
import { request } from "../../bridge/channel-client";
import { settingsChanges } from "./settings-draft";
export function SettingsPage({
  theme,
  setTheme,
}: {
  theme: string;
  setTheme: (value: string) => void;
}) {
  const [tab, setTab] = useState("General");
  const settings = useQuery("getServiceSettings");
  const { api, setShowConnection, notice, openAction } = useClient();
  const [base, setBase] = useState<RecordValue>({});
  const [draft, setDraft] = useState<RecordValue>({});
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (settings.loaded && !dirty) {
      setBase(settings.row);
      setDraft(
        editableValues(getOperation("patchServiceSettings").body, settings.row),
      );
    }
  }, [settings.row.version]);
  const update = (value: RecordValue) => {
    setDraft(value);
    setDirty(true);
  };
  const save = async () => {
    setError("");
    const body = settingsChanges(base, draft);
    if (!Object.keys(body).length) {
      setDirty(false);
      return;
    }
    const issues = validateBody("patchServiceSettings", body);
    if (issues.length) {
      setError(issues.join("\n"));
      return;
    }
    setBusy(true);
    try {
      const response = await request("patchServiceSettings", {
        headers: versionHeaders(base),
        body,
      });
      api.set("getServiceSettings", {}, response.data);
      setBase(record(response.data));
      setDraft(
        editableValues(
          getOperation("patchServiceSettings").body,
          response.data,
        ),
      );
      setDirty(false);
      notice("Settings saved.");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const fields = record(
    record(getOperation("patchServiceSettings").body).properties,
  );
  const schemaGroups: Record<string, [string, string][]> = {
    Permissions: [["permissions", "Permissions"]],
    Execution: [
      ["limits", "Execution limits"],
      ["pipeline", "Conversation pipeline"],
      ["context", "Context management"],
      ["search", "Web search"],
      ["working_copies", "File snapshots"],
    ],
    Retention: [
      ["limits", "Retention limits"],
      ["forks", "Fork retention"],
    ],
    "Data & recovery": [
      ["exports", "Export settings"],
      ["installations", "Installation settings"],
    ],
  };
  const groupSchema = (group: string) => {
    const schema = resolveSchema(
      record(getOperation("patchServiceSettings").body).$ref
        ? {
            $ref: `#/components/schemas/${({ permissions: "ToolPermissionSettings", limits: "Limits", pipeline: "PipelineSettings", context: "ContextSettings", search: "SearchSettings", working_copies: "WorkingCopySettings", forks: "ForkSettings", exports: "ExportSettings", installations: "InstallationSettings" } as Record<string, string>)[group]}`,
          }
        : fields[group],
    );
    if (group !== "limits") return schema;
    const retention = [
      "event_retention_days",
      "checkpoints_per_thread",
      "upgrade_backups",
    ];
    const properties = Object.fromEntries(
      Object.entries(record(schema.properties)).filter(
        ([key]) => retention.includes(key) === (tab === "Retention"),
      ),
    );
    return {
      ...schema,
      properties,
      required: (Array.isArray(schema.required) ? schema.required : []).filter(
        (key) => Object.hasOwn(properties, String(key)),
      ),
    };
  };
  return (
    <Localized>
      <section className="system-page settings-page">
        <SectionTitle
          eyebrow="MAKE IT YOURS"
          title="Settings"
          description="Control your workspace, models, and execution boundaries."
          actions={
            <>
              <OperationMenu groups={["Service", "Credentials", "Commands"]} />
              {tab !== "Providers & models" && tab !== "Workspace" && (
                <Button
                  primary
                  icon="check"
                  disabled={!dirty || busy}
                  onClick={() => void save()}
                >
                  Save changes
                </Button>
              )}
            </>
          }
        />
        <Tabs
          items={[
            "General",
            "Workspace",
            "Providers & models",
            "Model assignments",
            "Memory",
            "Permissions",
            "Execution",
            "Retention",
            "Data & recovery",
          ]}
          value={tab}
          onChange={setTab}
        />
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
        {tab === "General" ? (
          <div className="settings-body">
            <h3>Appearance</h3>
            <p className="muted">One workspace. Two ways to see it.</p>
            <div className="theme-options">
              {["dark", "light"].map((value) => (
                <button
                  key={value}
                  className={`theme-option ${theme === value ? "selected" : ""}`}
                  onClick={() => setTheme(value)}
                >
                  <Glyph name={value === "dark" ? "moon" : "sun"} size={30} />
                  <strong>{value === "dark" ? "Dark" : "Light"}</strong>
                  <span>
                    {value === "dark"
                      ? "Graphite surfaces, cool blue accents"
                      : "Clear surfaces, balanced contrast"}
                  </span>
                  {theme === value && <Glyph name="check" />}
                </button>
              ))}
            </div>
            <AppearanceSettings />
            <h3>Local service</h3>
            <div className="setting-row">
              <div>
                <strong>CoreService connection</strong>
                <p>
                  Use bundled CoreService or connect to an external service.
                </p>
              </div>
              <Button onClick={() => setShowConnection(true)}>
                Manage connection
              </Button>
            </div>
          </div>
        ) : tab === "Providers & models" ? (
          <div className="settings-body provider-settings-body">
            <ProviderSettings />
          </div>
        ) : tab === "Workspace" ? (
          <div className="settings-body">
            <WorkspaceSettings />
          </div>
        ) : (
          <div className="settings-body">
            {tab === "Model assignments" ? (
              <ModelAssignments value={draft} onChange={update} />
            ) : tab === "Memory" ? (
              <MemorySettings
                value={record(draft.memory)}
                onChange={(value) => update({ ...draft, memory: value })}
              />
            ) : (
              <>
                {tab === "Permissions" && (
                  <div className="inline-notice permission-settings-notice">
                    <p>
                      Set permissions in the conversation composer. Each session
                      has its own choice, which applies immediately to
                      subsequent tool calls.
                    </p>
                    <p>
                      These legacy defaults apply only to imported
                      configurations without a session permission choice.
                      Workspace overrides do not control sessions with their own
                      permissions.
                    </p>
                  </div>
                )}
                {(schemaGroups[tab] || []).map(([key, label]) => (
                  <SchemaFields
                    key={key}
                    schema={groupSchema(key)}
                    value={draft[key]}
                    label={label}
                    onChange={(value) => update({ ...draft, [key]: value })}
                  />
                ))}
                {tab === "Data & recovery" && (
                  <>
                    <h3>Data & recovery</h3>
                    <p className="muted small">
                      Database restoration is an offline CoreService operation.
                      Stop the service and follow the recovery guide before
                      replacing a database.
                    </p>
                    <Button
                      icon="settings"
                      onClick={() =>
                        openAction({
                          operation: "patchServiceSettings",
                          title: "Complete service configuration",
                          options: {
                            headers: versionHeaders(
                              settings.row,
                              settings.response?.headers.etag,
                            ),
                          },
                          initial: editableValues(
                            getOperation("patchServiceSettings").body,
                            settings.row,
                          ),
                        })
                      }
                    >
                      Complete service configuration
                    </Button>
                  </>
                )}
              </>
            )}
            {settings.error && (
              <p className="error-panel">{settings.error.message}</p>
            )}
            <details>
              <summary>Service diagnostics</summary>
              <DataView value={settings.row.diagnostics} />
            </details>
          </div>
        )}
      </section>
    </Localized>
  );
}
