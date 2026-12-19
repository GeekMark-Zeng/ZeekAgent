import { schemas } from "../../../../../packages/client-sdk/generated/schemas";
import { humanize } from "../../../../../packages/client-core/settings/schema-values";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Localized } from "../../../../../packages/design-system/i18n";
import { Field } from "../../../../../packages/design-system/ui";
import { ProviderSelect } from "./ProviderSelect";
import { SchemaFields } from "../shared/SchemaFields";
import { ProviderRuntimeSetup } from "./ProviderRuntimeSetup";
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
  const id = text(definition.integration_id);
  const match = optionForIntegration(id);
  const identity = record(definition.cloud_identity);
  const available = Object.entries(cloudModes).filter(([, mode]) =>
    mode.ids.includes(id),
  );
  const selected = cloudModes[text(identity.mode)];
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
                <details className="provider-create-advanced">
                  <summary>Authentication runtime</summary>
                  <Field label="Authentication SDK runtime reference">
                    <input
                      value={text(identity.sdk_runtime_ref)}
                      spellCheck={false}
                      placeholder={
                        id === "azurechatopenai"
                          ? "Install or enter the Azure identity SDK reference"
                          : "Use provider SDK when empty"
                      }
                      onChange={(event) =>
                        change({
                          ...definition,
                          cloud_identity: {
                            ...identity,
                            sdk_runtime_ref: event.target.value || null,
                          },
                        })
                      }
                    />
                  </Field>
                  {id === "azurechatopenai" && (
                    <ProviderRuntimeSetup
                      definition={{
                        integration_id: "azureaichatcompletionsmodel",
                        sdk_runtime_ref: identity.sdk_runtime_ref,
                      }}
                      onReference={(sdk_runtime_ref) =>
                        change({
                          ...definition,
                          cloud_identity: { ...identity, sdk_runtime_ref },
                        })
                      }
                    />
                  )}
                </details>
                <p className="muted small">
                  Identity runs on the CoreService host. Use absolute or ~/
                  paths on that host; existing CLI/profile login must already be
                  available.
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
