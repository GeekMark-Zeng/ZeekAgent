import { request as sendServiceRequest } from "../../../packages/desktop-bridge/channel-client";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { ProviderSettings } from "../../../apps/studio/src/features/providers/ProviderSettings";
import { SettingsNavigation } from "../../../apps/studio/src/features/settings/SettingsNavigation";
import type { SettingsCategory } from "../../../apps/studio/src/features/settings/settings-navigation";
import { userSettingsTarget } from "../../../apps/studio/src/features/settings/SettingsScope";
import { TaskChangeScope } from "../../../apps/studio/src/features/changes/TaskChangeScope";
import { PreferencesProvider } from "../../../apps/studio/src/preferences";
import { Context, type ClientContext } from "../../../apps/studio/src/state/client-context";
import { CoreApi } from "../../../packages/client-core/api";
import "../../../apps/studio/src/styles.css";
import "../../../apps/studio/src/features/changes/changes-panel.css";

const api = new CoreApi((...args) => sendServiceRequest(...args));
const provider = {
  id: "local", enabled: true, version: 1,
  definition: {
    name: "OpenAI", protocol: "openai_responses", base_url: "https://example.invalid",
    model_profiles: ["gpt-6.1-terra", "gpt-6-luna"].map(name => ({
      name, max_output_tokens: 128000, context_window_tokens: 1050000, vision: true,
      tool_calling: true, reasoning: true,
    })),
  },
};
api.set("listProviders", {}, { items: [provider] });
api.set("getProvider", { path: { provider_id: provider.id } }, provider);
function settle(valid?: boolean) {
  api.set("getJob", { path: { job_id: "probe" } }, {
    kind: "provider_test", status: valid === undefined ? "running" : "succeeded", result: { valid },
  });
}
Object.assign(window, { settle });
Object.assign(api, { mutate: async () => {
  settle();
  return { data: { job_id: "probe" } };
} });
const client = { api, workspaceId: "", connected: false } as ClientContext;
function Layout() {
  const [category, select] = useState<SettingsCategory>("Providers & models");
  const [scope, change] = useState(userSettingsTarget);
  const [checkpoint, toggle] = useState(false);
  return (
    <div style={{display: "grid", gridTemplateColumns: "210px minmax(0,1fr)", gap: 28, padding: 20, height: 590}}>
      <SettingsNavigation category={category} onSelect={select} query="" onQueryChange={() => {}}
        target={scope} onTargetChange={change} />
      <div>
        <ProviderSettings />
        <TaskChangeScope selected={checkpoint ? "checkpoint" : "all"} canChoose changeRange={toggle} />
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <PreferencesProvider><Context.Provider value={client}><Layout /></Context.Provider></PreferencesProvider>,
);
