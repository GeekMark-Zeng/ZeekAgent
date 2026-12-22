import { Button, Field, Glyph, Toggle } from "../../../../../packages/design-system/ui";
import { useQuery } from "../../state/queries";
import { useClient } from "../../state/client-context";
import { record, text, number, type RecordValue } from "../../../../../packages/client-core/records";
import { catalogModelRef, configuredModels } from "../../../../../packages/client-core/providers/model-profiles";
import { Localized } from "../../../../../packages/design-system/i18n";
import { SettingsReferencePicker } from "./SettingsReferencePicker";

export function MemorySettings({
  value,
  onChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
}) {
  const providers = useQuery("listProviders");
  const options = configuredModels(providers.rows);
  const embeddingProviders = providers.rows
    .filter(
      (provider) =>
        provider.enabled !== false &&
        record(provider.definition).embedding_profile &&
        text(record(provider.source).scope).startsWith("user"),
    )
    .map((provider) => ({
      value: text(provider.id),
      label: `${text(record(provider.definition).name)} · ${text(record(record(provider.definition).embedding_profile).model)}`,
    }));
  const { navigate, openAction } = useClient();
  const update = (key: string, next: unknown) =>
    onChange({ ...value, [key]: next });
  return (
    <Localized>
      <section className="settings-content-stack">
        <div>
          <h3>Long-term memory</h3>
          <p className="settings-section-description">
            Choose what the agent remembers and when it brings that knowledge
            into a session.
          </p>
        </div>
        <section className="settings-section-card">
          <div className="setting-row">
            <div>
              <div className="settings-section-heading">
                <Glyph name="brain" size={18} />
                <h4>Learn from sessions</h4>
              </div>
              <p className="settings-section-description">
                Extract useful knowledge after sessions.
              </p>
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
            <SettingsReferencePicker
              label="Memory extraction model"
              value={catalogModelRef(providers.rows, value.extraction_model_ref)}
              options={options}
              defaultLabel="Use session model"
              searchLabel="Search models"
              icon="cpu"
              onChange={(next) => update("extraction_model_ref", next)}
            />
          </Field>
        </section>
        <section className="settings-section-card">
          <div className="setting-row">
            <div>
              <div className="settings-section-heading">
                <Glyph name="search" size={18} />
                <h4>Recall relevant knowledge</h4>
              </div>
              <p className="settings-section-description">
                Find relevant knowledge before each model call.
              </p>
            </div>
            <Toggle
              label="Memory retrieval"
              checked={value.retrieval_enabled !== false}
              onChange={() =>
                update("retrieval_enabled", value.retrieval_enabled === false)
              }
            />
          </div>
          <Field label="Embedding provider">
            <SettingsReferencePicker
              label="Embedding provider"
              value={text(value.embedding_provider_ref)}
              options={embeddingProviders}
              defaultLabel="Keyword search only"
              searchLabel="Search providers"
              icon="database"
              onChange={(next) => update("embedding_provider_ref", next)}
            />
          </Field>
          <p className="settings-section-description">
            Add an embedding profile in Providers & models to enable semantic
            search.
          </p>
          <details className="settings-advanced">
            <summary>Advanced retrieval</summary>
            <p className="settings-section-description">
              Adjust how much retrieved knowledge is added to each model
              request.
            </p>
            <div className="settings-fields">
              <Field label="Maximum results">
                <input
                  type="number"
                  min={1}
                  value={number(value.top_k, 5)}
                  onChange={(e) => update("top_k", Number(e.target.value))}
                />
              </Field>
            </div>
          </details>
        </section>
        <div className="settings-action-row">
          <Button
            icon="brain"
            iconOnly={false}
            onClick={() => navigate("memories")}
          >
            Manage memory entries
          </Button>
          <Button
            icon="sync"
            iconOnly={false}
            onClick={() => openAction({ operation: "rebuildMemoryIndex" })}
          >
            Rebuild memory index
          </Button>
          <Button
            icon="activity"
            iconOnly={false}
            onClick={() => navigate("activity")}
          >
            View extraction jobs
          </Button>
        </div>
      </section>
    </Localized>
  );
}
