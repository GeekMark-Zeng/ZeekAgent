import { useState } from "react";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { useClient } from "../../state/client-context";
import { Button, Field } from "../../ui";
import { request } from "../../bridge/channel-client";
import { SchemaFields } from "../shared/SchemaFields";
import { schemas } from "../../contracts/schemas";
import { Localized } from "../../i18n";
import { ProviderRuntimeSetup } from "./ProviderRuntimeSetup";
import {
  providerDefinitionIssues,
  providerProtocols,
  providerUsesCredential,
} from "./provider-definition";
import { ProviderTargetFields } from "./ProviderTargetFields";
import { credentialHint } from "./provider-options";
import { ProviderSelect } from "./ProviderSelect";
export function ProviderConnection({
  provider,
  embedding = false,
}: {
  provider: RecordValue;
  embedding?: boolean;
}) {
  const [base, setBase] = useState(provider);
  const [definition, setDefinition] = useState(record(provider.definition));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { api, openAction, closeDialog } = useClient();
  const update = (key: string, value: unknown) =>
    setDefinition((current) => ({ ...current, [key]: value }));
  const save = async () => {
    const issues = providerDefinitionIssues(definition);
    if (issues.length) {
      setError(issues.join("\n"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const response = await request("patchProvider", {
        path: { provider_id: text(provider.id) },
        headers: versionHeaders(base),
        body: { definition },
      });
      setBase(record(response.data));
      setDefinition(record(record(response.data).definition));
      api.refresh("getProvider");
      api.refresh("listProviders");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  const credential = () =>
    openAction({
      operation: "createCredential",
      initial: {
        source: "env",
        kind: "provider_api_key",
        write_scope: { scope: "user" },
        env_var: "",
      },
      onSuccess: (credential) => {
        if (embedding)
          update("embedding_profile", {
            ...record(definition.embedding_profile),
            credential_ref: credential.id,
          });
        else update("credential_ref", credential.id);
        closeDialog();
      },
    });
  return (
    <Localized>
      <div className="provider-connection">
        {embedding ? (
          <>
            <h3>Embedding connection</h3>
            <p className="muted small">
              A separate connection for semantic memory retrieval.
            </p>
            {definition.embedding_profile === null ||
            definition.embedding_profile === undefined ? (
              <Button
                icon="plus"
                iconOnly={false}
                onClick={() =>
                  update("embedding_profile", {
                    base_url: text(definition.base_url),
                    model: "",
                    dimensions: 1536,
                    credential_ref: definition.credential_ref ?? null,
                  })
                }
              >
                Configure embeddings
              </Button>
            ) : (
              <SchemaFields
                schema={schemas.EmbeddingProfile}
                value={definition.embedding_profile}
                onChange={(value) => update("embedding_profile", value)}
              />
            )}
          </>
        ) : (
          <section className="settings-section-card">
            <div className="settings-section-heading">
              <h3>Connection endpoint</h3>
              <p className="settings-section-description">
                Choose the API format and address supplied by your provider.
              </p>
            </div>
            <div className="form-grid">
              <Field label="Name">
                <input
                  value={text(definition.name)}
                  onChange={(e) => update("name", e.target.value)}
                />
              </Field>
              <Field label="Protocol">
                <ProviderSelect
                  label="Protocol"
                  icon="plug"
                  value={text(definition.protocol)}
                  options={Object.entries(providerProtocols).map(
                    ([value, label]) => ({ value, label }),
                  )}
                  onChange={(value) => update("protocol", value)}
                />
              </Field>
            </div>
            <Field label="Base URL">
              <input
                value={text(definition.base_url)}
                onChange={(e) => update("base_url", e.target.value)}
              />
            </Field>
            <ProviderTargetFields
              definition={definition}
              onChange={setDefinition}
            />
          </section>
        )}
        <section className="settings-section-card">
          <div className="settings-section-heading">
            <h3>Authentication</h3>
            <p className="settings-section-description">
              {!embedding && !providerUsesCredential(definition)
                ? "This identity source uses no stored API key. Credentials are resolved on the CoreService host."
                : credentialHint(definition)}
            </p>
          </div>
          {!embedding && providerUsesCredential(definition) && (
            <Field label="Credential reference">
              <input
                value={text(definition.credential_ref)}
                placeholder="Environment or system keyring reference"
                onChange={(event) =>
                  update("credential_ref", event.target.value || null)
                }
              />
            </Field>
          )}
          <div className="settings-action-row">
            <Button
              icon="shield"
              iconOnly={false}
              disabled={!embedding && !providerUsesCredential(definition)}
              onClick={credential}
            >
              Register credential
            </Button>
            <Button
              icon="search"
              iconOnly={false}
              disabled={
                !text(
                  embedding
                    ? record(definition.embedding_profile).credential_ref
                    : definition.credential_ref,
                )
              }
              onClick={() =>
                openAction({
                  operation: "getCredential",
                  options: {
                    path: {
                      credential_id: text(
                        embedding
                          ? record(definition.embedding_profile).credential_ref
                          : definition.credential_ref,
                      ),
                    },
                  },
                })
              }
            >
              Inspect credential
            </Button>
          </div>
        </section>
        {!embedding && (
          <details className="provider-create-advanced settings-section-card">
            <summary>Advanced integration</summary>
            <p className="settings-section-description">
              Integration identifiers and SDK setup for providers that require a
              native runtime.
            </p>
            <div className="form-grid">
              <Field label="Integration type">
                <input
                  value={text(definition.integration_id)}
                  placeholder="Custom protocol when empty"
                  onChange={(event) =>
                    update("integration_id", event.target.value || null)
                  }
                />
              </Field>
              <Field label="SDK runtime reference">
                <input
                  value={text(definition.sdk_runtime_ref)}
                  placeholder="Installed SDK reference when required"
                  onChange={(event) =>
                    update("sdk_runtime_ref", event.target.value || null)
                  }
                />
              </Field>
            </div>
            <ProviderRuntimeSetup
              definition={definition}
              onReference={(value) => update("sdk_runtime_ref", value)}
            />
          </details>
        )}
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
        <div className="settings-action-row">
          <Button primary disabled={busy} onClick={() => void save()}>
            Save connection
          </Button>
          {embedding && (
            <Button
              disabled={busy}
              onClick={() => update("embedding_profile", null)}
            >
              Remove embedding profile
            </Button>
          )}
        </div>
      </div>
    </Localized>
  );
}
