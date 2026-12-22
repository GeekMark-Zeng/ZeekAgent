import { useEffect, useRef, useState } from "react";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { useClient } from "../../state/client-context";
import { captureConnection } from "../../../../../packages/client-core/service-scope";
import { Button, Field } from "../../../../../packages/design-system/ui";
import { request } from "../../../../../packages/desktop-bridge/channel-client";
import { Localized } from "../../../../../packages/design-system/i18n";
import { inspectLocalAdapter, ProviderRuntimeSetup } from "./ProviderRuntimeSetup";
import {
  providerDefinitionIssues,
  providerProtocols,
  providerUsesCredential,
  providerWriteScope,
} from "../../../../../packages/client-core/providers/provider-definition";
import { ProviderTargetFields } from "./ProviderTargetFields";
import { credentialHint } from "../../../../../packages/client-core/providers/provider-options";
import { ProviderSelect } from "./ProviderSelect";
export function ProviderConnection({
  provider,
  onDirtyChange,
  showAdapterSettings = false,
}: {
  provider: RecordValue;
  onDirtyChange?: (dirty: boolean) => void;
  showAdapterSettings?: boolean;
}) {
  const [base, setBase] = useState(provider);
  const [definition, setDefinition] = useState(record(provider.definition));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const advanced = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (showAdapterSettings && advanced.current) {
      advanced.current.open = true;
      advanced.current.querySelector("summary")?.focus();
    }
  }, [showAdapterSettings]);
  const dirty =
    JSON.stringify(definition) !== JSON.stringify(record(base.definition));
  useEffect(() => {
    if (busy || dirty || !provider.id || number(provider.version) <= number(base.version)) return;
    setBase(provider);
    setDefinition(record(provider.definition));
  }, [provider, busy, dirty, base.version]);
  useEffect(() => onDirtyChange?.(dirty || busy), [dirty, busy, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  const client = useClient();
  const { api, openAction, closeDialog } = client;
  const inspection = useRef<AbortController | null>(null);
  useEffect(() => () => inspection.current?.abort(), []);
  const currentConnection = useRef(client);
  currentConnection.current = client;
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
    const ownsConnection = captureConnection(client);
    try {
      if (client.serviceConnection?.mode === "managed" && definition.integration_id) {
        const controller = new AbortController();
        inspection.current = controller;
        await inspectLocalAdapter(definition, controller.signal);
        if (!ownsConnection(currentConnection.current)) return;
      }
      const response = await request("patchProvider", {
        path: { provider_id: text(provider.id) },
        headers: versionHeaders(base),
        body: { definition },
      });
      if (!ownsConnection(currentConnection.current)) return;
      const saved = record(response.data);
      setBase(saved);
      setDefinition((current) => current === definition ? record(saved.definition) : current);
      api.refresh("getProvider");
      api.refresh("listProviders");
    } catch (error) {
      if (ownsConnection(currentConnection.current))
        setError(error instanceof Error ? error.message : String(error));
    } finally {
      inspection.current = null;
      setBusy(false);
    }
  };
  const credential = () => {
    const ownsConnection = captureConnection(client);
    openAction({
      operation: "createCredential",
      initial: {
        source: "env",
        kind: "provider_api_key",
        write_scope: providerWriteScope(base),
        env_var: "",
      },
      onSuccess: (credential) => {
        if (!ownsConnection(currentConnection.current)) return;
        update("credential_ref", credential.id);
        closeDialog();
      },
    });
  };
  return (
    <Localized>
      <div className="provider-connection">
        {dirty && (
          <Button
            disabled={busy}
            onClick={() => {
              setDefinition(record(base.definition));
              setError("");
            }}
          >
            Discard changes
          </Button>
        )}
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
        <section className="settings-section-card">
          <div className="settings-section-heading">
            <h3>Authentication</h3>
            <p className="settings-section-description">
              {!providerUsesCredential(definition)
                ? "This identity source uses no stored API key. Credentials are resolved on the CoreService host."
                : credentialHint(definition)}
            </p>
          </div>
          {providerUsesCredential(definition) && (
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
              disabled={!provider.id || !providerUsesCredential(definition)}
              onClick={credential}
            >
              Register credential
            </Button>
            <Button
              icon="search"
              iconOnly={false}
              disabled={!text(definition.credential_ref)}
              onClick={() =>
                openAction({
                  operation: "getCredential",
                  options: {
                    path: {
                      credential_id: text(definition.credential_ref),
                    },
                  },
                })
              }
            >
              Inspect credential
            </Button>
          </div>
        </section>
        <details ref={advanced} className="provider-create-advanced settings-section-card">
          <summary>Advanced integration</summary>
          <p className="settings-section-description">
            Check the selected protocol without contacting the provider.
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
            {(client.serviceConnection?.mode === "external" || !!definition.sdk_runtime_ref) && (
              <Field label="SDK runtime reference">
                <input
                  value={text(definition.sdk_runtime_ref)}
                  readOnly={client.serviceConnection?.mode !== "external"}
                  onChange={(event) => update("sdk_runtime_ref", event.target.value || null)}
                />
              </Field>
            )}
          </div>
          <ProviderRuntimeSetup definition={definition} />
        </details>
        {error && (
          <p className="error-panel" role="alert">
            {error}
          </p>
        )}
        <div className="settings-action-row">
          <Button primary disabled={busy || !provider.id || !base.id} onClick={() => void save()}>
            Save connection
          </Button>
        </div>
      </div>
    </Localized>
  );
}
