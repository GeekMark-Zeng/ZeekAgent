import { request as sendServiceRequest } from "../../../packages/desktop-bridge/channel-client";
import { createRoot } from "react-dom/client";
import { SessionNavigation } from "../../../apps/studio/src/features/conversation/SessionNavigation";
import { Context, type ClientContext } from "../../../apps/studio/src/state/client-context";
import { CoreApi } from "../../../packages/client-core/api";
import { useQuery } from "../../../apps/studio/src/state/queries";
import type { ServiceRequest } from "../../../packages/client-sdk/protocol";
import "../../../apps/studio/src/styles.css";

const api = new CoreApi((...args) => sendServiceRequest(...args));
const folders = [
  { id: "w1", name: "Earlier" },
  { id: "w2", name: "Later" },
];
const make = (workspace_id: string, start: number, count: number) =>
  Array.from({ length: count }, (_, index) => {
    const id = workspace_id + "-" + (start + index);
    return { id, title: id, workspace_id };
  });

const calls: string[] = [];
const gates = new Map<string, () => void>();
Object.assign(window, {
  calls,
  release: (cursor: string) => gates.get(cursor)?.(),
  zeekDesktop: {
    async serviceRequest({ request_id, operation, query }: ServiceRequest) {
      function reply(data: unknown) {
        return { request_id, type: "response", response: { data, status: 200, headers: {} } };
      }
      if (operation === "listWorkspaces")
        return reply({ items: folders, snapshot_cursor: "folders", next_cursor: null });
      if (operation !== "listSessions") return reply({ status: "available" });
      const cursor = String(query.cursor || "first");
      calls.push(cursor);
      if (cursor === "first")
        return reply({ items: make("w1", 0, 1), snapshot_cursor: "stable", next_cursor: "fill" });
      if (cursor === "fill")
        return reply({ items: make("w2", 0, 30), snapshot_cursor: "stable", next_cursor: "older" });
      await new Promise<void>((resolve) => gates.set(cursor, resolve));
      const start = cursor === "older" ? 1 : 11;
      return reply({
        items: [...make("w1", start, 10), ...make("w2", start + 29, 10)],
        snapshot_cursor: "stable",
        next_cursor: cursor === "older" ? "last" : null,
      });
    },
  },
});
const client = {
  api,
  connected: true,
  endpoint: "test",
  page: "sessions",
  notice: console.error,
} as ClientContext;

function Sidebar() {
  const workspaces = useQuery("listWorkspaces");
  return (
    <aside className="explorer" style={{ height: 370, width: 244 }}>
      <SessionNavigation workspaces={workspaces.rows} />
    </aside>
  );
}

createRoot(document.getElementById("root")!).render(
  <Context.Provider value={client}>
    <Sidebar />
  </Context.Provider>,
);
