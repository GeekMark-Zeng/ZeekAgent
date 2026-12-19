import { request as sendServiceRequest } from "../../../packages/desktop-bridge/channel-client";
import { createRoot } from "react-dom/client";
import { ActionDialog } from "../../../apps/studio/src/features/shared/ActionDialog";
import { Context, type ClientContext } from "../../../apps/studio/src/state/client-context";
import { CoreApi } from "../../../packages/client-core/api";
import "../../../apps/studio/src/styles.css";

const root = createRoot(document.getElementById("root")!);
const api = new CoreApi((...args) => sendServiceRequest(...args));
function show(operation: "createAgent" | "createMcpServer" | "patchWorkspace") {
  const options = operation === "patchWorkspace" ? { path: { workspace_id: "deep" } } : {};
  if (operation === "patchWorkspace")
    api.set("getWorkspace", options, {
      id: "deep",
      version: 3,
      name: "Ledger",
      root_path: "C:/Projects/" + "long-folder/".repeat(17),
    });
  const client = {
    api,
    connected: false,
    workspaceId: "",
    dialog: { operation, options },
    closeDialog: () => root.render(null),
  } as ClientContext;
  root.render(
    <Context.Provider value={client}>
      <ActionDialog />
    </Context.Provider>,
  );
}
Object.assign(window, { showResource: show });
show("createMcpServer");
