import { Localized, useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../state/records";
import { Badge, Button } from "../../ui";
import { configuredModels } from "../providers/model-profiles";
import { DataView } from "../shared/DataView";

export function WorkspaceSummary({
  configuration,
  onEdit,
}: {
  configuration: RecordValue;
  onEdit: () => void;
}) {
  const t = useTranslation();
  const providers = useQuery("listProviders");
  const effective = record(configuration.effective);
  const context = record(effective.context);
  const memory = record(effective.memory);
  const modelRef = text(effective.model_ref);
  const modelName = configuredModels(providers.rows).find(
    (model) => model.value === modelRef,
  )?.label;
  const knownLabels: Record<string, string> = {
    build: t("Build"),
    ultrabuild: "UltraBuild",
    deepbuild: "Build",
    "builtin:ultrabuild": "UltraBuild",
    "builtin:deepbuild": "Build",
    plan: t("Plan"),
    trusted_local: t("Trusted local"),
    isolated: t("Isolated"),
  };
  const valueLabel = (value: unknown) => {
    const key = text(value);
    return key ? knownLabels[key] || t(key) : t("Not reported");
  };
  const enabledLabel = (value: unknown) =>
    t(
      value === true
        ? "Enabled"
        : value === false
          ? "Disabled"
          : "Not reported",
    );
  const summary = [
    ["Agent mode", valueLabel(effective.default_agent)],
    ["Execution mode", valueLabel(effective.execution_mode)],
    ["Model preference", modelName || modelRef || t("No workspace preference")],
  ];
  const sources = records(configuration.source_layers);
  const diagnostics = records(configuration.diagnostics);
  const scopes: Record<string, string> = {
    builtin: "Built-in defaults",
    legacy: "Legacy configuration",
    user_common: "Shared user configuration",
    user_zeek: "User configuration",
    workspace_common: "Shared workspace configuration",
    workspace_zeek: "Workspace configuration",
    plugin: "Plugin configuration",
  };
  return (
    <Localized>
      <section className="settings-section-card">
        <div className="settings-section-heading">
          <div>
            <h3>Workspace defaults</h3>
            <p className="settings-section-description">
              Effective defaults for this workspace. Session and turn choices
              can override them.
            </p>
          </div>
          <Button primary icon="settings" iconOnly={false} onClick={onEdit}>
            Edit workspace configuration
          </Button>
        </div>
        <dl className="settings-summary-grid">
          {summary.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd data-no-i18n>{value}</dd>
            </div>
          ))}
        </dl>
        <p className="settings-section-description">
          Permissions are set in each conversation.
        </p>
      </section>
      <section className="settings-section-card">
        <div className="settings-section-heading">
          <div>
            <h3>Context and memory</h3>
            <p className="settings-section-description">
              How conversation history and saved knowledge are used.
            </p>
          </div>
        </div>
        <dl className="settings-summary-grid">
          <div>
            <dt>Automatic compression</dt>
            <dd data-no-i18n>{enabledLabel(context.automatic_compression)}</dd>
          </div>
          <div>
            <dt>Recent turns kept in full</dt>
            <dd>
              {typeof context.recent_turns === "number"
                ? context.recent_turns
                : t("Not reported")}
            </dd>
          </div>
          <div>
            <dt>Memory retrieval</dt>
            <dd data-no-i18n>{enabledLabel(memory.retrieval_enabled)}</dd>
          </div>
          <div>
            <dt>Automatic extraction</dt>
            <dd data-no-i18n>{enabledLabel(memory.automatic_extraction)}</dd>
          </div>
        </dl>
      </section>
      {diagnostics.length > 0 && (
        <section className="settings-section-card">
          <h3>Configuration diagnostics</h3>
          <ul className="settings-diagnostics">
            {diagnostics.map((item, index) => (
              <li key={index} data-no-i18n>
                {text(item.message) || text(item.code)}
              </li>
            ))}
          </ul>
        </section>
      )}
      <details className="settings-disclosure">
        <summary>Configuration sources</summary>
        <p className="settings-section-description">
          Files reported by CoreService for these effective settings.
        </p>
        {sources.length ? (
          <div className="workspace-settings-sources">
            {sources.map((source, index) => (
              <div
                className="setting-row"
                key={`${text(source.qualified_name)}-${index}`}
              >
                <div>
                  <strong>
                    {t(scopes[text(source.scope)] || "Configuration source")}
                  </strong>
                  {text(source.path) && <p data-no-i18n>{text(source.path)}</p>}
                </div>
                <Badge>
                  {source.writable === true ? "Editable" : "Read only"}
                </Badge>
              </div>
            ))}
          </div>
        ) : (
          <p className="muted">No source files reported.</p>
        )}
      </details>
      <details className="settings-disclosure">
        <summary>Advanced configuration</summary>
        <p className="settings-section-description">
          Complete effective values, source identifiers and diagnostics for
          troubleshooting.
        </p>
        <DataView value={configuration} />
      </details>
    </Localized>
  );
}
