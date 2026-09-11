import { Button, Field, Toggle } from "../../ui";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { record, text, number, type RecordValue } from "../../state/records";
import { configuredModels } from "../providers/model-profiles";
import { Localized } from "../../i18n";
export function MemorySettings({
  value,
  onChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
}) {
  const providers = useQuery("listProviders");
  const options = configuredModels(providers.rows);
  const { navigate, openAction } = useClient();
  const update = (key: string, next: unknown) =>
    onChange({ ...value, [key]: next });
  return (
    <Localized>
      <section>
        <h3>Long-term memory</h3>
        <p className="muted small">
          Control extraction and retrieval independently of conversation model
          assignments.
        </p>
        <div className="setting-row">
          <div>
            <strong>Automatic extraction</strong>
            <p>Extract useful knowledge after conversations.</p>
          </div>
          <Toggle
            label="Automatic extraction"
            checked={value.automatic_extraction === true}
            onChange={() =>
              update("automatic_extraction", !value.automatic_extraction)
            }
          />
        </div>
        <Field label="Memory extraction model">
          <select
            value={text(value.extraction_model_ref)}
            onChange={(e) =>
              update("extraction_model_ref", e.target.value || null)
            }
          >
            <option value="">Use default model</option>
            {options.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </Field>
        <div className="setting-row">
          <div>
            <strong>Memory retrieval</strong>
            <p>Find relevant knowledge before each model call.</p>
          </div>
          <Toggle
            label="Memory retrieval"
            checked={value.retrieval_enabled !== false}
            onChange={() =>
              update("retrieval_enabled", value.retrieval_enabled === false)
            }
          />
        </div>
        <div className="form-grid">
          <Field label="Top-K results">
            <input
              type="number"
              min={1}
              value={number(value.top_k, 5)}
              onChange={(e) => update("top_k", Number(e.target.value))}
            />
          </Field>
          <Field label="Maximum injected tokens">
            <input
              type="number"
              min={1}
              value={number(value.max_injected_tokens, 2048)}
              onChange={(e) =>
                update("max_injected_tokens", Number(e.target.value))
              }
            />
          </Field>
        </div>
        <Field label="Embedding provider">
          <select
            value={text(value.embedding_provider_ref)}
            onChange={(e) =>
              update("embedding_provider_ref", e.target.value || null)
            }
          >
            <option value="">Keyword search only</option>
            {providers.rows
              .filter(
                (provider) =>
                  provider.enabled !== false &&
                  record(provider.definition).embedding_profile &&
                  text(record(provider.source).scope).startsWith("user"),
              )
              .map((provider) => (
                <option key={text(provider.id)} value={text(provider.id)}>
                  {text(record(provider.definition).name)} ·{" "}
                  {text(
                    record(record(provider.definition).embedding_profile).model,
                  )}
                </option>
              ))}
          </select>
        </Field>
        <p className="muted small">
          Configure the embedding connection and dimensions on the provider.
        </p>
        <div className="actions">
          <Button icon="brain" onClick={() => navigate("memories")}>
            Manage memory entries
          </Button>
          <Button
            icon="sync"
            onClick={() => openAction({ operation: "rebuildMemoryIndex" })}
          >
            Rebuild memory index
          </Button>
          <Button icon="activity" onClick={() => navigate("activity")}>
            View extraction jobs
          </Button>
        </div>
      </section>
    </Localized>
  );
}
