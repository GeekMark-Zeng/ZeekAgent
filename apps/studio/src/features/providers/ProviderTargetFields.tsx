import { schemas } from "../../../../../packages/client-sdk/generated/schemas";
import { humanize } from "../../../../../packages/client-core/settings/schema-values";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { ProviderSelect } from "./ProviderSelect";
import { azureCliRestriction } from "./ProviderRuntimeSetup";
import { SchemaFields } from "../shared/SchemaFields";
import { useClient } from "../../state/client-context";
import {
  cloudModes,
  initialTargetOptions,
  modelIdentityHint,
  optionForIntegration,
} from "../../../../../packages/client-core/providers/provider-options";
import { providerUsesCredential } from "../../../../../packages/client-core/providers/provider-definition";

export function ProviderTargetFields({
  definition,
  onChange,
}: {
  definition: RecordValue;
  onChange: (definition: RecordValue) => void;
}) {
  const { serviceConnection } = useClient();
  const t = useTranslation();
  const managed = serviceConnection?.mode === "managed";
  const id = text(definition.integration_id);
  const match = optionForIntegration(id);
  const identity = record(definition.cloud_identity);
  const available = Object.entries(cloudModes).filter(([, mode]) =>
    mode.ids.includes(id),
  );
  const selected = cloudModes[text(identity.mode)];
  const blocked = managed && identity.mode === "azure_cli";
  const change = (next: RecordValue) =>
    onChange(
      providerUsesCredential(next) ? next : { ...next, credential_ref: null },
    );
  return (
    <Localized>
      <div className="provider-target-fields">
        {match &&
          (() => {
            const [key, option] = match;
            const { oneOf: _choices, ...schema } = record(
              schemas[option.schema],
            );
            return (
              <section className="provider-target-section">
                <SchemaFields
                  schema={schema}
                  value={definition[key] ?? initialTargetOptions(id)[key]}
                  onChange={(value) => change({ ...definition, [key]: value })}
                  label={option.label}
                />
                {key === "watsonx" && (
                  <p className="muted small">
                    Choose exactly one project ID or space ID.
                  </p>
                )}
                {(key === "kalibr" || key === "spendguard") && (
                  <p className="muted small">
                    Routing references must point to configured provider/model
                    IDs. CoreService freezes and authorizes each underlying
                    model.
                  </p>
                )}
                {key === "oci" && (
                  <p className="muted small">
                    Identity file paths must be absolute or start with ~/.
                  </p>
                )}
              </section>
            );
          })()}
        {available.length > 0 && (
          <section className="provider-target-section">
            <Field label="Identity source">
              <ProviderSelect
                label="Identity source"
                icon="shield"
                value={text(identity.mode)}
                options={[
                  { value: "", label: "API key or existing token" },
                  ...available.map(([value, mode]) => ({
                    value,
                    label: mode.label,
                    disabled: managed && value === "azure_cli",
                    description: managed && value === "azure_cli" ? t("CLI installation unverified") : undefined,
                  })),
                ]}
                onChange={(mode) => {
                  change({
                    ...definition,
                    cloud_identity: mode
                      ? {
                          mode,
                          ...(identity.sdk_runtime_ref
                            ? { sdk_runtime_ref: identity.sdk_runtime_ref }
                            : {}),
                        }
                      : null,
                  });
                }}
              />
            </Field>
            {selected && (
              <>
                <div className="form-grid">
                  {selected.fields.map((key) => (
                    <Field key={key} label={humanize(key)}>
                      <input
                        value={text(identity[key])}
                        readOnly={blocked}
                        required={selected.required.includes(key)}
                        spellCheck={false}
                        onChange={(event) =>
                          change({
                            ...definition,
                            cloud_identity: {
                              ...identity,
                              [key]: event.target.value || null,
                            },
                          })
                        }
                      />
                    </Field>
                  ))}
                </div>
                {(serviceConnection?.mode === "external" || !!identity.sdk_runtime_ref) && (
                  <Field label="Authentication SDK runtime reference">
                    <input
                      value={text(identity.sdk_runtime_ref)}
                      readOnly={serviceConnection?.mode !== "external"}
                      spellCheck={false}
                      onChange={(event) =>
                        change({
                          ...definition,
                          cloud_identity: { ...identity, sdk_runtime_ref: event.target.value || null },
                        })
                      }
                    />
                  </Field>
                )}
                <p className="muted small">
                  {blocked ? azureCliRestriction :
                    "Identity is resolved on the service host. Use an absolute path or a path starting with ~/."}
                </p>
              </>
            )}
          </section>
        )}
        {!!id && <p className="muted small">{modelIdentityHint(definition)}</p>}
      </div>
    </Localized>
  );
}
