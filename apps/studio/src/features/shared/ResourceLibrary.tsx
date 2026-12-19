import { useId, useRef, useState } from "react";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import {
  nameOf,
  record,
  text,
  sourceLabel,
  versionHeaders,
} from "../../../../../packages/client-core/records";
import {
  defaultValue,
  editableValues,
  getOperation,
  operations,
} from "../../../../../packages/client-core/settings/schema-values";
import {
  SectionTitle,
  DialogTitle,
  Button,
  Glyph,
  IconButton,
  Badge,
  type IconName,
} from "../../../../../packages/design-system/ui";
import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import { OperationMenu } from "./OperationMenu";
import { DataView } from "./DataView";
import { Localized } from "../../../../../packages/design-system/i18n";
import { CatalogDetails } from "./CatalogDetails";
import { useModalFocus } from "./use-modal-focus";
import { SkillStateControl } from "./SkillStateControl";
interface CatalogConfig {
  title: string;
  group: string;
  icon: IconName;
  list: OperationId;
  create?: OperationId;
  get: OperationId;
  patch: OperationId;
  remove?: OperationId;
  parameter: string;
  description: string;
}
export const catalogs: Record<string, CatalogConfig> = {
  agents: {
    title: "Agents",
    group: "Agents",
    icon: "users",
    list: "listAgents",
    create: "createAgent",
    get: "getAgent",
    patch: "patchAgent",
    remove: "deleteAgent",
    parameter: "agent_id",
    description: "Give every task the right expertise.",
  },
  skills: {
    title: "Skills",
    group: "Skills",
    icon: "book",
    list: "listSkills",
    create: "createSkill",
    get: "getSkill",
    patch: "patchSkill",
    remove: "deleteSkill",
    parameter: "skill_id",
    description: "Reusable knowledge, activated when it matters.",
  },
  mcp: {
    title: "MCP servers",
    group: "MCP",
    icon: "plug",
    list: "listMcpServers",
    create: "createMcpServer",
    get: "getMcpServer",
    patch: "patchMcpServer",
    remove: "deleteMcpServer",
    parameter: "server_id",
    description: "Connect your agent to tools and services.",
  },
  plugins: {
    title: "Plugins",
    group: "Plugins",
    icon: "puzzle",
    list: "listPlugins",
    get: "getPlugin",
    patch: "patchPlugin",
    remove: "deletePlugin",
    parameter: "plugin_id",
    description: "Tools and knowledge, installed together.",
  },
  memories: {
    title: "Memory entries",
    group: "Memories",
    icon: "brain",
    list: "listMemories",
    create: "createMemory",
    get: "getMemory",
    patch: "patchMemory",
    remove: "deleteMemory",
    parameter: "memory_id",
    description: "Useful knowledge that carries across sessions.",
  },
};
export function ResourceLibrary({ kind }: { kind: string }) {
  const config = catalogs[kind];
  const { openAction, workspaceId, api, notice } = useClient();
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const panel = useRef<HTMLElement>(null);
  const detailTitle = useId();
  useModalFocus(panel, () => setSelected(null), !!selected);
  const options = { query: workspaceId ? { workspace_id: workspaceId } : {} };
  const listing = useQuery(config.list, options);
  const detail = useQuery(
    config.get,
    { path: { [config.parameter]: selected || "" } },
    !!selected,
  );
  const query = filter.toLowerCase();
  const rows = query ? listing.rows.filter((row) => JSON.stringify(row).toLowerCase().includes(query)) : listing.rows;
  const writeScope = workspaceId
    ? { scope: "workspace", workspace_id: workspaceId }
    : { scope: "user" };
  const writable =
    kind === "memories" || record(detail.row.source).writable !== false;
  const menuIds =
    selected && kind === "skills" && !writable
      ? operations
          .filter(
            (operation) =>
              operation.group === config.group &&
              operation.id !== config.remove,
          )
          .map((operation) => operation.id)
      : undefined;
  const edit = () =>
    openAction({
      operation: config.patch,
      options: {
        path: { [config.parameter]: selected! },
        headers: versionHeaders(detail.row, detail.response?.headers.etag),
      },
      initial: editableValues(getOperation(config.patch).body, detail.row),
    });
  return (
    <Localized>
      <section className="resource-page">
        <SectionTitle
          title={config.title}
          description={config.description}
          actions={
            <>
              <div className="search-field">
                <Glyph name="search" />
                <input
                  aria-label="Filter resources"
                  placeholder="Search resources…"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                />
              </div>
              <IconButton
                icon="refresh"
                label="Refresh"
                onClick={() =>
                  void listing.reload().catch((error) => notice(error.message))
                }
              />
              <OperationMenu
                groups={[config.group]}
                ids={menuIds}
                scope={{ [config.parameter]: selected || "" }}
              />
              {config.create && (
                <Button
                  icon="plus"
                  primary
                  onClick={() =>
                    openAction({
                      operation: config.create!,
                      initial: {
                        ...record(
                          defaultValue(getOperation(config.create!).body),
                        ),
                        ...(kind === "memories"
                          ? {
                              scope: workspaceId ? "workspace" : "user",
                              ...(workspaceId
                                ? { workspace_id: workspaceId }
                                : {}),
                            }
                          : { write_scope: writeScope }),
                      },
                    })
                  }
                >
                  Create
                </Button>
              )}
              {["skills", "plugins"].includes(kind) && (
                <Button
                  primary={!config.create}
                  iconOnly={false}
                  icon="upload"
                  onClick={() =>
                    openAction({
                      operation:
                        kind === "skills"
                          ? "planSkillImport"
                          : "planPluginImport",
                      initial: {
                        source_ref: { kind: "local", path: "" },
                        write_scope: writeScope,
                        conflict_policy: "reject",
                      },
                    })
                  }
                >
                  Import
                </Button>
              )}
              {kind === "memories" && (
                <Button
                  icon="search"
                  onClick={() =>
                    openAction({
                      operation: "searchMemories",
                      initial: {
                        query: filter,
                        scope: workspaceId ? "workspace" : "user",
                        ...(workspaceId ? { workspace_id: workspaceId } : {}),
                        mode: "auto",
                        limit: 20,
                      },
                    })
                  }
                >
                  Search memory
                </Button>
              )}
            </>
          }
        />
        {listing.error && (
          <p className="error-panel">{listing.error.message}</p>
        )}
        <div className="resource-grid">
          {rows.map((row) => (
            <button
              key={text(row.id)}
              className="resource-card"
              onClick={() => setSelected(text(row.id))}
            >
              <div className="resource-card-top">
                <span className={`resource-icon ${kind}`}>
                  <Glyph name={config.icon} size={23} />
                </span>
                <h3 data-no-i18n>{nameOf(row)}</h3>
                <Badge>
                  {kind === "memories"
                    ? text(row.scope)
                    : sourceLabel(row.source)}
                </Badge>
              </div>
              <p data-no-i18n>
                {text(record(row.definition).description) ||
                  text(row.content) ||
                  text(row.description)}
              </p>
              <div className="resource-card-bottom">
                <span
                  className={`status-dot ${row.enabled === false ? "idle" : "completed"}`}
                />
                {kind === "memories"
                  ? text(row.status)
                  : row.enabled === false
                    ? "Disabled"
                    : "Enabled"}
                <span>v{text(row.version, String(row.version ?? 1))}</span>
              </div>
            </button>
          ))}
        </div>
        {listing.loaded && !listing.error && !rows.length && (
          <p className="empty" role="status">
            <Glyph name={config.icon} size={28} />
            No matching resources.
          </p>
        )}
        {!!listing.row.next_cursor && (
          <Button
            onClick={() =>
              void api
                .list(config.list, options)
                .then((rows) =>
                  api.set(config.list, options, {
                    ...listing.row,
                    items: rows,
                    next_cursor: null,
                  }),
                )
                .catch((error) => notice(error.message))
            }
          >
            Load more
          </Button>
        )}
        {selected && (
          <div
            className="detail-backdrop"
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) setSelected(null);
            }}
          >
            <aside
              ref={panel}
              className="resource-detail"
              role="dialog"
              aria-modal="true"
              aria-labelledby={detailTitle}
            >
              <header>
                <DialogTitle icon={config.icon} id={detailTitle} literal={kind !== "memories" && !!nameOf(detail.row)}>
                  {kind === "memories" ? "Memory entry" : nameOf(detail.row) || config.title}
                </DialogTitle>
                <IconButton
                  icon="close"
                  label="Close dialog"
                  onClick={() => setSelected(null)}
                />
              </header>
              <div className="resource-detail-body">
                {!detail.loaded && !detail.error ? (
                  <p role="status" className="muted">Loading…</p>
                ) : detail.error ? (
                  <p className="error-panel">{detail.error.message}</p>
                ) : (
                  <CatalogDetails
                    key={`${kind}:${selected}`}
                    kind={kind}
                    row={detail.row}
                  />
                )}
              </div>
              <footer>
                {kind === "skills" && detail.loaded && !detail.error && (
                  <SkillStateControl key={selected} skill={detail.row} />
                )}
                <Button
                  icon="edit"
                  iconOnly={false}
                  disabled={!detail.loaded || !!detail.error || !writable}
                  onClick={edit}
                >
                  Edit
                </Button>
                {detail.loaded && !detail.error && !writable && config.create && (
                  <Button
                    icon="copy"
                    iconOnly={false}
                    onClick={() =>
                      openAction({
                        operation: config.create!,
                        initial: {
                          definition: {
                            ...record(detail.row.definition),
                            ...(kind === "agents" &&
                            record(detail.row.source).scope === "builtin"
                              ? { extends: "builtin" }
                              : {}),
                          },
                          write_scope: writeScope,
                          enabled: true,
                        },
                      })
                    }
                  >
                    Create editable override
                  </Button>
                )}
                <OperationMenu
                  groups={[config.group]}
                  ids={menuIds}
                  scope={{ [config.parameter]: selected }}
                />
                {config.remove && (
                  <Button
                    danger
                    icon="trash"
                    className="resource-remove"
                    disabled={!detail.loaded || !!detail.error || !writable}
                    onClick={() =>
                      openAction({
                        operation: config.remove!,
                        options: {
                          path: { [config.parameter]: selected },
                          headers: versionHeaders(
                            detail.row,
                            detail.response?.headers.etag,
                          ),
                        },
                        onSuccess: () => setSelected(null),
                      })
                    }
                  >
                    Delete
                  </Button>
                )}
              </footer>
            </aside>
          </div>
        )}
      </section>
    </Localized>
  );
}
