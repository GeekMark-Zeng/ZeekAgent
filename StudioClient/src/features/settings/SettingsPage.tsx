import { useEffect, useState } from "react";
import { AppearanceSettings } from "../../AppearanceSettings";
import { Button, Glyph, SectionTitle, Tabs } from "../../ui";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { useQuery } from "../../state/queries";
import {
  editableValues,
  getOperation,
  validateBody,
} from "../../contracts/schema-tools";
import { record, versionHeaders, type RecordValue } from "../../state/records";
import { ProviderSettings } from "../providers/ProviderSettings";
import { ModelAssignments } from "./ModelAssignments";
import { MemorySettings } from "./MemorySettings";
import { WorkspaceSettings } from "./WorkspaceSettings";
import { ArchivedSessions } from "./ArchivedSessions";
import { DefaultAgentMode } from "./DefaultAgentMode";
import { request } from "../../bridge/channel-client";
import { settingsChanges } from "./settings-draft";
import {
  ServiceSettingsPanels,
  SettingsDisclosure,
} from "./ServiceSettingsPanels";
import "../../styles/settings.css";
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
      if ("default_agent" in body) api.refresh("getWorkspaceConfiguration");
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
              {tab !== "Providers & models" &&
                tab !== "Workspace" &&
                tab !== "Archived sessions" &&
                (tab !== "General" || dirty) && (
                  <Button
                    primary
                    icon="check"
                    disabled={!dirty || busy || !settings.loaded}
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
            "Archived sessions",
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
            <DefaultAgentMode
              value={draft}
              disabled={!settings.loaded || busy}
              onChange={update}
            />
            {settings.error && (
              <p className="error-panel">{settings.error.message}</p>
            )}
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
              <Button
                icon="plug"
                iconOnly={false}
                onClick={() => setShowConnection(true)}
              >
                Manage connection
              </Button>
            </div>
          </div>
        ) : tab === "Providers & models" ? (
          <div className="settings-body provider-settings-body">
            <ProviderSettings />
          </div>
        ) : tab === "Archived sessions" ? (
          <div className="settings-body">
            <ArchivedSessions />
          </div>
        ) : tab === "Workspace" ? (
          <div className="settings-body">
            <WorkspaceSettings />
          </div>
        ) : (
          <div className="settings-body">
            <p className="settings-scope-note">
              Service defaults. Save changes to apply these settings.
            </p>
            {!settings.loaded && !settings.error && (
              <p role="status" className="settings-empty-state">
                Loading settings...
              </p>
            )}
            <fieldset
              className="settings-form-content"
              disabled={!settings.loaded || busy}
            >
              {tab === "Model assignments" ? (
                <ModelAssignments value={draft} onChange={update} />
              ) : tab === "Memory" ? (
                <MemorySettings
                  value={record(draft.memory)}
                  onChange={(value) => update({ ...draft, memory: value })}
                />
              ) : (
                <>
                  <ServiceSettingsPanels
                    tab={tab}
                    value={draft}
                    onChange={update}
                  />
                  {tab === "Data & recovery" && (
                    <section className="settings-section-card settings-recovery-card">
                      <div className="settings-section-heading">
                        <Glyph name="history" />
                        <h3>Recovery & diagnostics</h3>
                      </div>
                      <p className="settings-section-description">
                        Database restoration is an offline CoreService
                        operation. Stop the service and follow the recovery
                        guide before replacing a database.
                      </p>
                      <Button
                        icon="settings"
                        iconOnly={false}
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
                    </section>
                  )}
                </>
              )}
            </fieldset>
            {settings.error && (
              <p className="error-panel">{settings.error.message}</p>
            )}
            {Array.isArray(settings.row.diagnostics) &&
              settings.row.diagnostics.length > 0 && (
                <SettingsDisclosure title="Service diagnostics">
                  <DataView value={settings.row.diagnostics} />
                </SettingsDisclosure>
              )}
          </div>
        )}
      </section>
    </Localized>
  );
}
