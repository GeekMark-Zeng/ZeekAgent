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
          <>
            <div className="form-grid">
              <Field label="Name">
                <input
                  value={text(definition.name)}
                  onChange={(e) => update("name", e.target.value)}
                />
              </Field>
              <Field label="Protocol">
                <select
                  value={text(definition.protocol)}
                  onChange={(e) => update("protocol", e.target.value)}
                >
                  <option value="openai_chat">OpenAI Chat Completions</option>
                  <option value="openai_responses">OpenAI Responses</option>
                  <option value="anthropic_messages">Anthropic Messages</option>
                </select>
              </Field>
            </div>
            <Field label="Base URL">
              <input
                value={text(definition.base_url)}
                onChange={(e) => update("base_url", e.target.value)}
              />
            </Field>
            <Field label="Credential reference">
              <input
                value={text(definition.credential_ref)}
                placeholder="Environment or system keyring reference"
                onChange={(e) =>
                  update("credential_ref", e.target.value || null)
                }
              />
            </Field>
          </>
        )}
        <div className="actions">
          <Button icon="shield" onClick={credential}>
            Register credential
          </Button>
          <Button
            icon="search"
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
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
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
