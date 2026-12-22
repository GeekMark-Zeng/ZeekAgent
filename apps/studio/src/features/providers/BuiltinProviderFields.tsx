import type { ReactNode } from "react";
import { Glyph } from "../../../../../packages/design-system/ui";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Localized } from "../../../../../packages/design-system/i18n";
import { ProviderCreateFields } from "./ProviderCreateFields";
import {
  optionForIntegration,
  supportsModelDiscovery,
} from "../../../../../packages/client-core/providers/provider-options";

export function BuiltinProviderFields({
  value,
  onChange,
  integration,
  children,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
  integration: RecordValue;
  children: ReactNode;
}) {
  const definition = record(value.definition);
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
            !!definition.cloud_identity
          }
        >
          <summary>Advanced connection settings</summary>
          <ProviderCreateFields value={value} onChange={onChange}>
            {null}
          </ProviderCreateFields>
        </details>
      </div>
    </Localized>
  );
}
