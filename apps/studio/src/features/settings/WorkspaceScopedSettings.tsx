import { useEffect, useRef, useState } from "react";
import { validateBody } from "../../../../../packages/client-core/settings/schema-tools";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  record,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Badge, Button, Field } from "../../../../../packages/design-system/ui";
import { WorkspaceProfile } from "./WorkspaceProfile";
import { CoordinationAvailability } from "./CoordinationAvailability";
import { catalogModelRef, configuredModels } from "../../../../../packages/client-core/providers/model-profiles";
import { SettingsReferencePicker } from "./SettingsReferencePicker";
import {
  SettingControl,
  settingValue,
  updateSetting,
  type SettingSpec,
} from "./SettingControl";
import {
  serviceSections,
  type SettingsSection,
} from "./service-settings-sections";
import type { SettingsCategory } from "./settings-navigation";

const workspaceSections: Partial<Record<SettingsCategory, SettingsSection[]>> =
  {
    Workspace: [
      {
        title: "Workspace defaults",
        description: "Defaults for new sessions in this workspace.",
        fields: [
          {
            path: "execution_mode",
            label: "Execution environment",
            choices: [
              ["trusted_local", "Trusted local"],
              ["isolated", "Isolated"],
            ],
          },
        ],
      },
    ],
    "Model assignments": [
      {
        title: "Model assignments",
        description: "Override only the models needed by this workspace.",
        fields: [
          { path: "model_ref", label: "Default session model" },
          { path: "context.summary_model_ref", label: "Summary model" },
        ],
      },
    ],
    Memory: [
      {
        title: "Long-term memory",
        description: "Workspace overrides for memory extraction and retrieval.",
        fields: [
          {
            path: "memory.automatic_extraction",
            label: "Automatic extraction",
          },
          {
            path: "memory.extraction_model_ref",
            label: "Memory extraction model",
          },
          { path: "memory.retrieval_enabled", label: "Memory retrieval" },
          { path: "memory.top_k", label: "Maximum results" },
        ],
      },
    ],
    Execution: serviceSections.Execution.filter(
      (section) =>
        section.title === "New task mode" || section.title === "Session context" || section.title === "Web search",
    ),
  };

export function WorkspaceScopedSettings({
  category,
  onDirtyChange,
}: {
  category: SettingsCategory;
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const { workspaceId, api, notice } = useClient();
  const t = useTranslation();
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const options = { path: { workspace_id: workspaceId } };
  const active = !!workspaceId && category !== "Appearance";
  const query = useQuery("getWorkspaceConfiguration", options, active);
  const providers = useQuery(
    "listProviders",
    { query: { workspace_id: workspaceId } },
    active,
  );
  const [base, setBase] = useState<RecordValue>({});
  const [edits, setEdits] = useState<RecordValue>({});
  const [resets, setResets] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [profileDirty, setProfileDirty] = useState(false);
  const [error, setError] = useState("");
  const dirty = Object.keys(edits).length > 0 || resets.length > 0;
  useEffect(() => {
    onDirtyChange?.(dirty || busy || profileDirty);
  }, [dirty, busy, profileDirty, onDirtyChange]);
  useEffect(() => {
    if (query.loaded && !dirty) setBase(query.row);
  }, [query.row, query.loaded, dirty]);
  const effective = record(base.effective),
    inherited = record(base.inherited),
    overrides = record(base.overrides);
  let draft = effective;
  for (const path of resets)
    draft = updateSetting(draft, path, settingValue(inherited, path));
  for (const [path, value] of Object.entries(edits))
    draft = updateSetting(draft, path, value);
  const update = (spec: SettingSpec, value: unknown) => {
    setEdits((current) => ({ ...current, [spec.path]: value }));
    setResets((current) => current.filter((path) => path !== spec.path));
    setError("");
  };
  const reset = (path: string) => {
    setEdits((current) =>
      Object.fromEntries(
        Object.entries(current).filter(([key]) => key !== path),
      ),
    );
    if (settingValue(overrides, path) !== undefined)
      setResets((current) => [...new Set([...current, path])]);
  };
  const discard = () => {
    setEdits({});
    setResets([]);
    setError("");
  };
  const save = async () => {
    let body: RecordValue = {};
    for (const [path, value] of Object.entries(edits))
      body = updateSetting(body, path, value);
    if (resets.length) body.reset_fields = resets;
    const issues = validateBody("patchWorkspaceConfiguration", body);
    if (issues.length) {
      setError(issues.join("\n"));
      return;
    }
    setBusy(true);
    try {
      const result = await api.mutate("patchWorkspaceConfiguration", {
        ...options,
        headers: versionHeaders(base),
        body,
      });
      if (!mounted.current) return;
      api.set("getWorkspaceConfiguration", options, result.data);
      api.refresh("getWorkspace");
      setBase(record(result.data));
      discard();
      notice("Settings saved.");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const sections = workspaceSections[category] || [];
  const resourcePage = ["Providers & models", "Archived sessions"].includes(
    category,
  );
  // Keep edits mounted while local display settings are open, without reading or writing the service.
  if (category === "Appearance" || (resourcePage && !dirty)) return null;
  return (
    <Localized>
      <div className="settings-body settings-content-stack">
        <div className="settings-scope-note settings-scope-actions">
          <p>
            Unset workspace settings follow user settings. Only edited values
            are saved here.
          </p>
          {dirty && (
            <div className="settings-action-row">
              <Button disabled={busy} onClick={discard}>
                Discard changes
              </Button>
              <Button
                primary
                disabled={busy || !query.loaded}
                onClick={() => void save()}
              >
                Save changes
              </Button>
            </div>
          )}
        </div>
        {!workspaceId ? (
          <p className="empty">
            Select a workspace to configure its overrides.
          </p>
        ) : (
          <>
            {category === "Workspace" && (
              <>
                <CoordinationAvailability key={`intake:${workspaceId}`} workspaceId={workspaceId} />
                <WorkspaceProfile key={workspaceId} id={workspaceId} onDirty={setProfileDirty}/>
              </>
            )}
            {query.error && (
              <p role="alert" className="error-panel">
                {query.error.message}
              </p>
            )}
            {!query.loaded && !query.error && (
              <p role="status">Loading workspace configuration...</p>
            )}
            {error && (
              <p role="alert" className="error-panel">
                {error}
              </p>
            )}
            <fieldset
              className="settings-form-content"
              hidden={resourcePage}
              disabled={busy || !query.loaded || !!query.error}
            >
              {sections.map((section) => (
                <section key={section.title} className="settings-section-card">
                  <h3>{section.title}</h3>
                  <p className="settings-section-description">
                    {section.description}
                  </p>
                  <div className="settings-fields">
                    {[
                      ...(section.fields || []),
                      ...(section.advanced || []),
                    ].map((spec) => {
                      const overridden =
                        !resets.includes(spec.path) &&
                        (Object.hasOwn(edits, spec.path) ||
                          settingValue(overrides, spec.path) !== undefined);
                      return (
                        <div className="scoped-setting" key={spec.path}>
                          <div className="scoped-setting-source">
                            <Badge>
                              {overridden
                                ? "Overridden in workspace"
                                : spec.path === "execution_mode"
                                  ? "Built-in defaults"
                                  : "Inherited from user settings"}
                            </Badge>
                            {overridden && (
                              <Button
                                aria-label={t(
                                  "Reset {name} to user settings",
                                ).replace("{name}", t(spec.label))}
                                onClick={() => reset(spec.path)}
                              >
                                Use user setting
                              </Button>
                            )}
                          </div>
                          {spec.path.endsWith("model_ref") ? (
                            <Field label={spec.label}>
                              <SettingsReferencePicker
                                label={spec.label}
                                value={catalogModelRef(providers.rows, settingValue(draft, spec.path))}
                                options={configuredModels(providers.rows)}
                                defaultLabel="Use session model"
                                searchLabel="Search models"
                                icon="cpu"
                                onChange={(value) => update(spec, value)}
                              />
                            </Field>
                          ) : (
                            <SettingControl
                              spec={spec}
                              value={draft}
                              onChange={(value) =>
                                update(spec, settingValue(value, spec.path))
                              }
                            />
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              ))}
            </fieldset>
            {category === "Memory" && (
              <p className="settings-scope-note">
                The embedding provider is a shared user setting.
              </p>
            )}
            {category === "Model assignments" && (
              <p className="settings-scope-note">
                Intent analysis uses the shared user setting.
              </p>
            )}
            {(category === "Execution" ||
              (!sections.length &&
                !["Providers & models", "Archived sessions"].includes(
                  category,
                ))) && (
              <div className="settings-section-card">
                <h3>User-level settings</h3>
                <p className="settings-section-description">
                  Appearance, service connections, shared execution limits,
                  verification policy and data retention apply to all
                  workspaces. Configure them in User settings. Session
                  permissions remain controlled by each session.
                </p>
              </div>
            )}
          </>
        )}
      </div>
    </Localized>
  );
}
