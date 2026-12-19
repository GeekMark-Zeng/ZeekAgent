import { request as sendServiceRequest } from "../../../packages/desktop-bridge/channel-client";
import { createRoot } from "react-dom/client";
import { WindowControls } from "../../../apps/studio/src/WindowControls";
import { ResourceLibrary } from "../../../apps/studio/src/features/shared/ResourceLibrary";
import { Context, type ClientContext } from "../../../apps/studio/src/state/client-context";
import { CoreApi } from "../../../packages/client-core/api";
import "../../../apps/studio/src/styles.css";

const api = new CoreApi((...args) => sendServiceRequest(...args));
const resource = {
  id: "review",
  definition: { name: "Review", license: "Project license", allowed_tools: ["read_file", "list_directory"] },
  source: { scope: "builtin", writable: false },
};
api.set("listSkills", { query: {} }, { items: [resource] });
api.set("getSkill", { path: { skill_id: resource.id } }, resource);
const client = { api, workspaceId: "", connected: false, page: "skills" } as ClientContext;
Object.defineProperty(window, "zeekDesktop", {
  value: {
    window: {
      isMaximized: async () => false,
      onResized: async () => () => {},
      close: async () => { document.body.dataset.closeRequested = "true"; },
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <Context.Provider value={client}>
    <div className="app desktop-window explorer-hidden">
      <header className="topbar">
        <span className="topbar-spacer" />
        <WindowControls onError={message => { throw new Error(message); }} />
      </header>
      <div className="workspace-frame">
        <main className="main-shell">
          <ResourceLibrary kind="skills" />
        </main>
      </div>
    </div>
  </Context.Provider>,
);
