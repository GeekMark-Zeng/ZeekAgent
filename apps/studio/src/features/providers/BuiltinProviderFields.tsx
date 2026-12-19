import type { ReactNode } from "react";
import { Field, Glyph } from "../../../../../packages/design-system/ui";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ProviderCreateFields } from "./ProviderCreateFields";
import {
  canInstallSdk,
  providerSupport,
  sdkIntegrations,
} from "../../../../../packages/client-core/providers/provider-definition";
import {
  optionForIntegration,
  supportsModelDiscovery,
} from "../../../../../packages/client-core/providers/provider-options";
import { useClient } from "../../state/client-context";

export function BuiltinProviderFields({
  value,
  onChange,
  integration,
  children,
  proxyEnv,
  onProxyChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  integration: RecordValue;
  children: ReactNode;
  proxyEnv: string;
  onProxyChange: (value: string) => void;
}) {
  const { serviceConnection } = useClient();
  const definition = record(value.definition);
  const needsSdk = sdkIntegrations.has(text(definition.integration_id));
  const localSdk = canInstallSdk(text(definition.integration_id));
  return (
    <Localized>
      <div className="builtin-provider-fields">
        <div className="builtin-connect-summary">
          <Glyph name="plug" size={24} />
          <div>
            <strong data-no-i18n>{text(definition.name)}</strong>
            <p data-no-i18n>
              {text(definition.base_url) || text(integration.name)}
            </p>
          </div>
        </div>
        {children}
        <div className="builtin-preset-summary">
          <h4>Account models</h4>
          <p className="muted">
            {supportsModelDiscovery(definition)
              ? "Connect first, then discover the models available to your account or add a model ID."
              : "This integration requires explicit model or deployment IDs. Model discovery is not supported."}
          </p>
        </div>
        {needsSdk && (localSdk || serviceConnection?.mode !== "managed") && (
          <p className="builtin-sdk-note">
            <Glyph name="download" size={17} />
            {serviceConnection?.mode === "managed"
              ? providerSupport[text(definition.integration_id)]?.bundled
                ? "SDK included with Studio. First connection prepares it locally without a download."
                : "Connecting downloads the current compatible SDK or reuses your installed version. You can cancel setup."
              : "For an external service, install its SDK with CoreService CLI and enter the resulting reference in advanced settings."}
          </p>
        )}
        {needsSdk && !localSdk && serviceConnection?.mode === "managed" && (
          <p className="inline-notice">
            This SDK lock requires another platform. Use a matching CoreService
            host and an installed runtime reference.
          </p>
        )}
        {Array.isArray(integration.constraints) &&
          integration.constraints.length > 0 && (
            <details className="provider-create-advanced">
              <summary>Integration requirements</summary>
              <ul data-no-i18n>
                {(Array.isArray(integration.constraints)
                  ? integration.constraints
                  : []
                ).map((constraint, index) => (
                  <li key={index}>{String(constraint)}</li>
                ))}
              </ul>
            </details>
          )}
        <details
          className="provider-create-advanced"
          open={
            !definition.base_url ||
            !!optionForIntegration(text(definition.integration_id)) ||
            !!definition.cloud_identity ||
            (needsSdk && (!localSdk || serviceConnection?.mode !== "managed"))
          }
        >
          <summary>Advanced connection settings</summary>
          {needsSdk && localSdk && serviceConnection?.mode === "managed" && (
            <Field label="Installer proxy environment variable">
              <input
                value={proxyEnv}
                onChange={(event) => onProxyChange(event.target.value)}
                placeholder="Optional: HTTPS_PROXY"
                autoComplete="off"
                pattern="[A-Za-z_][A-Za-z0-9_]*"
              />
            </Field>
          )}
          <ProviderCreateFields value={value} onChange={onChange}>
            {null}
          </ProviderCreateFields>
        </details>
      </div>
    </Localized>
  );
}
