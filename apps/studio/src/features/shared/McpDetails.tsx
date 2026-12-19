import { useState } from "react";
import { useClient } from "../../state/client-context";
import { useCurrentSession, useQuery } from "../../state/queries";
import {
  text,
  record,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Badge, Button, Field, Tabs } from "../../../../../packages/design-system/ui";
import { DataView } from "./DataView";
import { ServerFacts } from "./ResourceFacts";
import { JobMonitor } from "./JobMonitor";
import { AuthorizationMonitor } from "./AuthorizationMonitor";
import { Localized } from "../../../../../packages/design-system/i18n";
import type { ActionDialog } from "../../state/client-context";
export function mcpToolAction(tool: RecordValue): ActionDialog {
  return {
    operation: "patchMcpTool",
    options: {
      path: { tool_id: text(tool.id) },
      headers: versionHeaders(tool),
    },
    initial: { enabled: !tool.enabled, catalog_digest: tool.catalog_digest },
    lockedFields: ["catalog_digest"],
    lockVersion: true,
  };
}
export function mcpConnectionInput(session: RecordValue) {
  return {
    session_id: session.id,
    execution_context: {
      mode: session.execution_mode,
      ...(session.working_copy_id
        ? { working_copy_id: session.working_copy_id }
        : {}),
    },
  };
}
export function closeMcpAction(connection: RecordValue): ActionDialog {
  return {
    operation: "closeMcpConnection",
    options: {
      path: { server_id: text(connection.server_id) },
      query: { session_id: connection.session_id },
      headers: versionHeaders(connection),
    },
    lockVersion: true,
  };
}
export function McpDetails({ server }: { server: RecordValue }) {
  const { openAction, api, notice, selectedSessionId } = useClient();
  const session = useCurrentSession();
  const [tab, setTab] = useState("Connections");
  const [authorizationId, setAuthorizationId] = useState("");
  const serverId = text(server.id);
  const options = {
    path: { server_id: serverId },
    query: selectedSessionId ? { session_id: selectedSessionId } : {},
  };
  const connections = useQuery(
    "listMcpConnections",
    options,
    !!serverId && tab === "Connections",
  );
  const tools = useQuery(
    "listMcpTools",
    options,
    !!serverId && tab === "Tools",
  );
  const listing = tab === "Tools" ? tools : connections;
  return (
    <Localized>
      <Tabs
        items={["Connections", "Tools", "Authorization", "Configuration"]}
        value={tab}
        onChange={setTab}
      />
      {tab === "Connections" ? (
        <>
          <ServerFacts server={server} />
          <div className="schema-heading">
            <h3>Session connections</h3>
            <Button
              primary
              icon="plug"
              disabled={!selectedSessionId || !server.enabled}
              onClick={() =>
                openAction({
                  operation: "createMcpConnection",
                  options: { path: { server_id: serverId } },
                  initial: mcpConnectionInput(session.row),
                })
              }
            >
              Connect
            </Button>
          </div>
          {!selectedSessionId && (
            <p className="muted">Choose a session before connecting.</p>
          )}
          {!!selectedSessionId && !server.enabled && <p className="muted">Enable the server before connecting.</p>}
          {!!selectedSessionId && server.enabled === true && connections.loaded && !connections.error &&
            !connections.rows.length && <p className="muted">No connections for this session.</p>}
          {connections.rows.map((connection) => (
            <div className="mcp-connection" key={text(connection.id)}>
              <div className="schema-heading">
                <strong>{text(connection.session_id)}</strong>
                <Badge>{text(connection.status)}</Badge>
                <Button
                  icon="close"
                  iconOnly={false}
                  disabled={["disconnected", "closing"].includes(
                    text(connection.status),
                  )}
                  onClick={() => openAction(closeMcpAction(connection))}
                >
                  Disconnect
                </Button>
              </div>
              {!!connection.job_id && (
                <JobMonitor id={text(connection.job_id)} />
              )}
              <details>
                <summary>Connection details</summary>
                <DataView value={connection} />
              </details>
            </div>
          ))}
        </>
      ) : tab === "Tools" ? (
        <>
          <h3>Discovered tools</h3>
          {tools.loaded && !tools.error && !tools.rows.length && <p className="muted">No tools discovered yet.</p>}
          {tools.rows.map((tool) => (
            <div className="mcp-tool" key={text(tool.id)}>
              <div className="schema-heading">
                <strong data-no-i18n>{text(tool.name)}</strong>
                <Button
                  icon={tool.enabled ? "pause" : "play"}
                  iconOnly={false}
                  disabled={!tool.catalog_approved}
                  onClick={() => openAction(mcpToolAction(tool))}
                >
                  {tool.enabled ? "Disable tool" : "Enable tool"}
                </Button>
              </div>
              <p data-no-i18n>{text(tool.description)}</p>
              {!tool.catalog_approved && (
                <p className="inline-notice">
                  The tool catalog is awaiting approval.
                </p>
              )}
              <details>
                <summary>Input and output</summary>
                <DataView
                  value={{
                    input_schema: tool.input_schema,
                    output_schema: tool.output_schema,
                    annotations: tool.annotations,
                  }}
                />
              </details>
            </div>
          ))}
        </>
      ) : tab === "Authorization" ? (
        <>
          <div className="schema-heading">
            <Badge>{text(server.authorization_status)}</Badge>
            <Button
              primary
              icon="shield"
              onClick={() =>
                openAction({
                  operation: "createMcpAuthorization",
                  options: { path: { server_id: serverId } },
                  initial: {
                    session_id: selectedSessionId || null,
                    scopes: [],
                  },
                  onSuccess: (result) => setAuthorizationId(text(result.id)),
                })
              }
            >
              Authorize connection
            </Button>
          </div>
          <p>
            Authorization opens in your browser. The service receives the
            callback and stores the credential reference.
          </p>
          {authorizationId && <AuthorizationMonitor id={authorizationId} />}
        </>
      ) : (
        <DataView value={server} />
      )}
      {["Tools", "Connections"].includes(tab) && listing.error && (
        <p className="error-panel">{listing.error.message}</p>
      )}
      {["Tools", "Connections"].includes(tab) && !!listing.row.next_cursor && (
        <Button
          icon="down"
          onClick={() =>
            void api
              .list(
                tab === "Tools" ? "listMcpTools" : "listMcpConnections",
                options,
              )
              .then((rows) =>
                api.set(
                  tab === "Tools" ? "listMcpTools" : "listMcpConnections",
                  options,
                  { ...listing.row, items: rows, next_cursor: null },
                ),
              )
              .catch((error) => notice(error.message))
          }
        >
          Load more
        </Button>
      )}
    </Localized>
  );
}
