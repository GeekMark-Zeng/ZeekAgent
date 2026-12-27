import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AppearanceSettings } from "../../AppearanceSettings";
import { Button, Glyph, SectionTitle } from "../../../../../packages/design-system/ui";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Context, useClient } from "../../state/client-context";
import { captureConnection, serviceScope } from "../../../../../packages/client-core/service-scope";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { useQuery } from "../../state/queries";
import {
  editableValues,
  getOperation,
  validateBody,
} from "../../../../../packages/client-core/settings/schema-tools";
import { number, record, versionHeaders, type RecordValue } from "../../../../../packages/client-core/records";
import { ProviderSettings } from "../providers/ProviderSettings";
import { ModelAssignments } from "./ModelAssignments";
import { MemorySettings } from "./MemorySettings";
import { CoordinationMemories } from "./CoordinationMemories";
import { WorkspaceSettings } from "./WorkspaceSettings";
import { ArchivedSessions } from "./ArchivedSessions";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { settingsChanges } from "../../../../../packages/client-core/settings/settings-draft";
import {
  ServiceSettingsPanels,
  SettingsDisclosure,
} from "./ServiceSettingsPanels";
import "../../styles/settings.css";
import { settingsPanelId, type SettingsCategory } from "./settings-navigation";
import type { ThemePreference } from "../../use-theme";
import { ThemeSettings } from "./ThemeSettings";
import { userSettingsTarget, type SettingsTarget } from "./SettingsScope";
import { WorkspaceScopedSettings } from "./WorkspaceScopedSettings";
import { CoordinationAvailability } from "./CoordinationAvailability";
import { FactoryReset } from "./FactoryReset";

interface SettingsPageProps {
  theme: ThemePreference;
  setTheme: (value: ThemePreference) => void;
  category: SettingsCategory;
  searchQuery?: string;
  target?: SettingsTarget;
  onTargetChange?: (target: SettingsTarget) => void;
  onDirtyChange?: (dirty: boolean) => void;
}

export function SettingsPage(props: SettingsPageProps) {
  const client = useClient();
  const target = props.target ?? userSettingsTarget;
  const workspaceId = target.kind === "workspace" ? target.workspaceId : "";
  return (
    <Context.Provider value={{ ...client, workspaceId }}>
      <SettingsContents
        {...props}
        target={target}
        key={JSON.stringify([serviceScope(client), target.kind, workspaceId])}
      />
    </Context.Provider>
  );
}

function SettingsContents({
  theme,
  setTheme,
  category: tab,
  searchQuery = "",
  target = userSettingsTarget,
  onTargetChange,
  onDirtyChange,
}: SettingsPageProps) {
  const workspaceScope = target.kind === "workspace";
  const page = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (page.current) page.current.scrollTop = 0;
  }, [tab]);
  const settings = useQuery("getServiceSettings", {}, !workspaceScope);
  const client = useClient();
  const { api, setShowConnection, notice, openAction } = client;
  const currentConnection = useRef(client);
  currentConnection.current = client;
  const [edit, setEdit] = useState<{ base: RecordValue; draft: RecordValue }>();
  const dirty = !!edit;
  const editableCategory = ![
    "General", "Providers & models", "Workspace", "Archived sessions", "Permissions",
  ].includes(tab);
  const base = edit?.base ?? settings.row;
  const draft = useMemo(
    () => edit?.draft ?? editableValues(getOperation("patchServiceSettings").body, base),
    [edit, base],
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [workspaceDirty, setWorkspaceDirty] = useState(false);
  const [providerDirty, setProviderDirty] = useState(false);
  useEffect(() => {
    onDirtyChange?.(
      (!workspaceScope && (dirty || busy)) || workspaceDirty || providerDirty,
    );
  }, [
    workspaceScope,
    dirty,
    busy,
    workspaceDirty,
    providerDirty,
    onDirtyChange,
  ]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const update = (value: RecordValue) => setEdit({ base, draft: value });
  const save = async () => {
    setError("");
    const body = settingsChanges(base, draft);
    if (!Object.keys(body).length) {
      setEdit(undefined);
      return;
    }
    const issues = validateBody("patchServiceSettings", body);
    if (issues.length) {
      setError(issues.join("\n"));
      return;
    }
    setBusy(true);
    const ownsConnection = captureConnection(client);
    try {
      const response = await request("patchServiceSettings", {
        headers: versionHeaders(base),
        body,
      });
      if (!ownsConnection(currentConnection.current)) return;
      const latest = record(api.snapshot(api.key("getServiceSettings")).data);
      if (number(latest.version) <= number(record(response.data).version))
        api.set("getServiceSettings", {}, response.data);
      api.invalidateOperation("getWorkspaceConfiguration");
      setEdit(undefined);
      notice("Settings saved.");
    } catch (error) {
      if (ownsConnection(currentConnection.current))
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <section
        ref={page}
        id={settingsPanelId}
        className="system-page settings-page"
        role="tabpanel"
        aria-label={tab}
      >
        <SectionTitle
          title={tab}
          actions={
            <>
              {!workspaceScope && (
                <OperationMenu
                  groups={["Service", "Credentials", "Commands"]}
                />
              )}
              {!workspaceScope && dirty && (
                <Button
                  disabled={busy}
                  onClick={() => {
                    setEdit(undefined);
                    setError("");
                  }}
                >
                  Discard changes
                </Button>
              )}
              {!workspaceScope && (dirty || editableCategory) && (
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
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
        {workspaceScope && (
          <WorkspaceScopedSettings
            category={tab}
            onDirtyChange={setWorkspaceDirty}
          />
        )}
        {workspaceScope &&
        (!target.workspaceId ||
          !["Providers & models", "Archived sessions"].includes(
            tab,
          )) ? null : tab === "General" ? (
          <div className="settings-body general-settings">
            {settings.error && (
              <p className="error-panel">{settings.error.message}</p>
            )}
            <ThemeSettings value={theme} onChange={setTheme} />
            <CoordinationAvailability />
            <AppearanceSettings />
            <section className="settings-local-service">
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
              <FactoryReset managed={client.connected && client.serviceConnection?.mode === "managed"} />
            </section>
          </div>
        ) : tab === "Providers & models" ? (
          <div className="settings-body provider-settings-body">
            <ProviderSettings onDirtyChange={setProviderDirty} />
          </div>
        ) : tab === "Archived sessions" ? (
          <div className="settings-body">
            <ArchivedSessions />
          </div>
        ) : tab === "Workspace" ? (
          <div className="settings-body">
            <WorkspaceSettings
              configureDisabled={dirty || busy || providerDirty}
              onConfigure={
                onTargetChange
                  ? (workspaceId) =>
                      onTargetChange({
                        kind: "workspace",
                        workspaceId,
                      })
                  : undefined
              }
            />
          </div>
        ) : (
          <div className="settings-body">
            {tab !== "Permissions" && (
              <p className="settings-scope-note">
                Service defaults. Save changes to apply these settings.
              </p>
            )}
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
                    searchQuery={searchQuery}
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
            {tab === "Memory" && !workspaceScope && <CoordinationMemories />}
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
