import { useMemo, useState } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Badge, Button, Field, IconButton, Tabs } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { ProviderMark } from "./ProviderMark";
import { builtinPresets } from "../../../../../packages/client-core/providers/builtin-presets";
import {
  canInstallSdk,
  providerSupport,
  sdkIntegrations,
} from "../../../../../packages/client-core/providers/provider-definition";
import { initialTargetOptions } from "../../../../../packages/client-core/providers/provider-options";
import { openExternal } from "../../../../../packages/desktop-bridge/channel-client";

export function BuiltinProviders({
  providers,
  onConnected,
}: {
  providers: RecordValue[];
  onConnected: (provider: RecordValue) => void;
}) {
  const { openAction, workspaceId, notice, serviceConnection } = useClient();
  const catalog = useQuery("listProviderIntegrations");
  const [filter, setFilter] = useState("");
  const [status, setStatus] = useState("Available");
  const t = useTranslation();
  const rows = useMemo(
    () =>
      catalog.rows
        .filter((item) => {
          const state = text(item.implementation_status);
          return (
            (status === "All integrations" ||
              (status === "Available"
                ? state === "available"
                : state === "pending")) &&
            [
              item.id,
              item.name,
              builtinPresets[text(item.id)]?.label,
              item.package,
            ]
              .join(" ")
              .toLowerCase()
              .includes(filter.trim().toLowerCase())
          );
        })
        .sort(
          (a, b) =>
            Number(!!builtinPresets[text(b.id)]) -
              Number(!!builtinPresets[text(a.id)]) ||
            text(a.name).localeCompare(text(b.name)),
        ),
    [catalog.data, filter, status],
  );
  const connect = (integration: RecordValue) => {
    const id = text(integration.id);
    const preset = builtinPresets[id];
    const supported = Array.isArray(integration.supported_protocols)
      ? integration.supported_protocols.map(String)
      : [];
    const protocol =
      preset && supported.includes(preset.protocol)
        ? preset.protocol
        : supported[0];
    if (!protocol || integration.implementation_status !== "available") return;
    openAction({
      operation: "createProvider",
      title: `${t("Connect provider")}: ${preset?.label || text(integration.name)}`,
      initial: {
        definition: {
          name: preset?.label || text(integration.name),
          integration_id: id,
          protocol,
          base_url:
            text(record(integration.default_base_urls)[protocol]) ||
            preset?.baseUrl ||
            "",
          credential_ref: null,
          model_profiles: [],
          ...initialTargetOptions(id),
        },
        write_scope: workspaceId
          ? { scope: "workspace", workspace_id: workspaceId }
          : { scope: "user" },
        enabled: true,
      },
      onSuccess: onConnected,
    });
  };
  return (
    <Localized>
      <section className="builtin-providers">
        <div className="builtin-provider-toolbar">
          <Field label="Search built-in providers">
            <input
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              placeholder="Search by name or integration"
            />
          </Field>
          <IconButton
            icon="refresh"
            label="Refresh catalog"
            onClick={() =>
              void catalog.reload().catch((error) => notice(error.message))
            }
          />
        </div>
        <Tabs
          items={["Available", "Pending adapters", "All integrations"]}
          value={status}
          onChange={setStatus}
        />
        <p className="muted small">
          Choose an integration and configure its credentials or identity. Some
          providers also require an explicit cloud target, deployment or local
          runtime.
        </p>
        {catalog.error && (
          <p className="error-panel" role="alert">
            {catalog.error.message}
          </p>
        )}
        {!catalog.loaded && !catalog.error && <p role="status">Loading…</p>}
        <div className="builtin-provider-grid">
          {rows.map((integration) => {
            const id = text(integration.id),
              preset = builtinPresets[id];
            const linked = providers.filter(
              (provider) => record(provider.definition).integration_id === id,
            );
            return (
              <article className="builtin-provider-card" key={id}>
                <div className="builtin-provider-card-heading">
                  <ProviderMark name={preset?.label || text(integration.name)} />
                  <div>
                    <h4 data-no-i18n>
                      {preset?.label || text(integration.name)}
                    </h4>
                    <small data-no-i18n>{text(integration.name)}</small>
                  </div>
                  <Badge>
                    {integration.implementation_status === "available"
                      ? "Available"
                      : "Pending adapter"}
                  </Badge>
                </div>
                <p className="muted small">
                  {integration.implementation_status !== "available"
                    ? "This adapter is not executable in the current CoreService."
                    : sdkIntegrations.has(id)
                      ? canInstallSdk(id)
                        ? providerSupport[id]?.bundled &&
                          serviceConnection?.mode === "managed"
                          ? "SDK included with Studio. No download needed."
                          : "Downloads the current compatible SDK on first connection."
                        : "Requires a matching platform and installed SDK runtime."
                      : preset
                        ? "Connect, then discover account models or add a model ID."
                        : "Requires endpoint or model configuration."}
                </p>
                <div className="builtin-provider-card-actions">
                  {linked.length > 0 && (
                    <Button onClick={() => onConnected(linked[0])}>
                      Manage connection
                    </Button>
                  )}
                  <Button
                    primary={linked.length === 0}
                    icon="plus"
                    iconOnly={false}
                    disabled={integration.implementation_status !== "available"}
                    onClick={() => connect(integration)}
                  >
                    {linked.length ? "Add connection" : "Connect provider"}
                  </Button>
                  <IconButton
                    icon="book"
                    label="Integration details"
                    onClick={() =>
                      openAction({
                        operation: "getProviderIntegration",
                        options: { path: { integration_id: id } },
                      })
                    }
                  />
                  <IconButton
                    icon="right"
                    label="Provider documentation"
                    onClick={() =>
                      void openExternal(
                        text(integration.documentation_url),
                      ).catch((error) => notice(error.message))
                    }
                  />
                </div>
              </article>
            );
          })}
        </div>
        {catalog.loaded && !rows.length && (
          <p className="empty">No matching providers.</p>
        )}
        <p className="muted small">
          <span>Catalog revision</span>{" "}
          <code data-no-i18n>{text(catalog.row.revision)}</code>
        </p>
      </section>
    </Localized>
  );
}
