import { schemas } from "../../contracts/schemas";
import { humanize } from "../../contracts/schema-tools";
import { record, text, type RecordValue } from "../../state/records";
import { Localized, useTranslation } from "../../i18n";
import { Field } from "../../ui";
import { SchemaFields } from "../shared/SchemaFields";
import { ProviderRuntimeSetup } from "./ProviderRuntimeSetup";
import {
  cloudModes,
  initialTargetOptions,
  modelIdentityHint,
  optionForIntegration,
} from "./provider-options";
import { providerUsesCredential } from "./provider-definition";

export function ProviderTargetFields({
  definition,
  onChange,
}: {
  definition: RecordValue;
  onChange: (definition: RecordValue) => void;
}) {
  const t = useTranslation();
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
              <select
                value={text(identity.mode)}
                onChange={(event) => {
                  const mode = event.target.value;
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
              >
                <option value="">API key or existing token</option>
                {available.map(([value, mode]) => (
                  <option key={value} value={value}>
                    {t(mode.label)}
                  </option>
                ))}
              </select>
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
