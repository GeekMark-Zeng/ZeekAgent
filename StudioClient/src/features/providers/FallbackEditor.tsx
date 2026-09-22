import { useState } from "react";
import { useQuery } from "../../state/queries";
import {
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { useClient } from "../../state/client-context";
import { request } from "../../bridge/channel-client";
import { configuredModels } from "./model-profiles";
import { Button, Field, IconButton } from "../../ui";
import { Localized } from "../../i18n";
import { ProviderSelect } from "./ProviderSelect";
export function FallbackEditor({ provider }: { provider: RecordValue }) {
  const [base, setBase] = useState(provider);
  const definition = record(base.definition);
  const [chain, setChain] = useState<string[]>(
    Array.isArray(definition.fallback_model_refs)
      ? (definition.fallback_model_refs as string[])
      : [],
  );
  const [candidate, setCandidate] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const providers = useQuery("listProviders");
  const options = configuredModels(providers.rows);
  const { api } = useClient();
  const save = async () => {
    setBusy(true);
    try {
      const response = await request("patchProvider", {
        path: { provider_id: text(base.id) },
        headers: versionHeaders(base),
        body: { definition: { ...definition, fallback_model_refs: chain } },
      });
      setBase(record(response.data));
      api.refresh("getProvider");
      api.refresh("listProviders");
      setError("");
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="settings-section-card">
        <h3>Fallback order</h3>
        <p className="muted small">
          Try these configured models in order when the current model is
          unavailable.
        </p>
        {chain.map((reference, index) => (
          <div className="fallback-row" key={reference}>
            <span>{index + 1}</span>
            <code>
              {options.find((option) => option.value === reference)?.label ||
                reference}
            </code>
            <IconButton
              icon="down"
              label="Move down"
              disabled={index === chain.length - 1}
              onClick={() =>
                setChain((current) => {
                  const next = [...current];
                  [next[index], next[index + 1]] = [
                    next[index + 1],
                    next[index],
                  ];
                  return next;
                })
              }
            />
            <IconButton
              icon="trash"
              label="Remove fallback"
              onClick={() =>
                setChain((current) =>
                  current.filter((value) => value !== reference),
                )
              }
            />
          </div>
        ))}
        <Field label="Fallback model">
          <ProviderSelect
            label="Fallback model"
            icon="cpu"
            value={candidate}
            options={[
              { value: "", label: "Choose a configured model" },
              ...options
                .filter((option) => !chain.includes(option.value))
                .map((option) => ({ ...option, literal: true })),
            ]}
            searchLabel="Search models"
            onChange={setCandidate}
          />
        </Field>
        <div className="actions">
          <Button
            icon="plus"
            iconOnly={false}
            disabled={!candidate}
            onClick={() => {
              setChain((current) => [...current, candidate]);
              setCandidate("");
            }}
          >
            Add fallback
          </Button>
          <Button primary disabled={busy} onClick={() => void save()}>
            Save fallbacks
          </Button>
        </div>
        {error && <p className="error-panel">{error}</p>}
      </div>
    </Localized>
  );
}
