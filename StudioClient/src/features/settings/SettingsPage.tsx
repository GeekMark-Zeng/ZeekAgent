import { useState } from "react";
import { AppearanceSettings } from "../../AppearanceSettings";
import { Button, Glyph, SectionTitle, Tabs } from "../../ui";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { OperationMenu } from "../shared/OperationMenu";
import { DataView } from "../shared/DataView";
import { useQuery } from "../../state/queries";
import { editableValues, getOperation } from "../../contracts/schema-tools";
import { versionHeaders } from "../../state/records";
export function SettingsPage({
  theme,
  setTheme,
}: {
  theme: string;
  setTheme: (value: string) => void;
}) {
  const [tab, setTab] = useState("General");
  const settings = useQuery("getServiceSettings");
  const { openAction, setShowConnection } = useClient();
  return (
    <Localized>
      <section className="settings-page">
        <SectionTitle
          eyebrow="MAKE IT YOURS"
          title="Settings"
          description="Control your workspace, models, and execution boundaries."
          actions={
            <OperationMenu groups={["Service", "Credentials", "Commands"]} />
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
                  <span>
                    <strong>{value === "dark" ? "Dark" : "Light"}</strong>
                    <small>
                      {value === "dark"
                        ? "Graphite surfaces, cool blue accents"
                        : "Clear surfaces, balanced contrast"}
                    </small>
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
                <p>CoreService runs independently on this device.</p>
              </div>
              <Button onClick={() => setShowConnection(true)}>
                Manage connection
              </Button>
            </div>
          </div>
        ) : (
          <div className="settings-body">
            <h3>{tab}</h3>
            <Button
              icon="edit"
              primary
              onClick={() =>
                openAction({
                  operation: "patchServiceSettings",
                  options: {
                    headers: versionHeaders(
                      settings.row,
                      settings.response?.headers.etag,
                    ),
                  },
                  initial: editableValues(
                    getOperation("patchServiceSettings").body,
                    settings.data,
                  ),
                })
              }
            >
              Edit settings
            </Button>
            <DataView value={settings.data} />
          </div>
        )}
      </section>
    </Localized>
  );
}
