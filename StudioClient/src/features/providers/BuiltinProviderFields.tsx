import type { ReactNode } from "react";
import { Field, Glyph } from "../../ui";
import { record, records, text, type RecordValue } from "../../state/records";
import { Localized } from "../../i18n";
import { ProviderCreateFields } from "./ProviderCreateFields";
import { sdkIntegrations } from "./provider-definition";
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
  const models = records(definition.model_profiles);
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
          <h4>Included models</h4>
          {models.length ? (
            <>
              <div className="builtin-provider-models" data-no-i18n>
                {models.map((model) => (
                  <span key={text(model.name)}>{text(model.name)}</span>
                ))}
              </div>
              <p className="muted small">
                These are editable client presets, not a live account
                verification.
              </p>
            </>
          ) : (
            <p className="muted">
              Add a model in advanced settings, or connect first and discover
              the models available to your account.
            </p>
          )}
        </div>
        {needsSdk && (
          <p className="builtin-sdk-note">
            <Glyph name="download" size={17} />
            {serviceConnection?.mode === "managed"
              ? "Connecting installs or reuses the locked SDK in the built-in service. You can cancel while it installs."
              : "For an external service, install its SDK with CoreService CLI and enter the resulting reference in advanced settings."}
          </p>
        )}
        <details
          className="provider-create-advanced"
          open={
            !definition.base_url ||
            (needsSdk && serviceConnection?.mode !== "managed")
          }
        >
          <summary>Advanced connection settings</summary>
          {needsSdk && serviceConnection?.mode === "managed" && (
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
