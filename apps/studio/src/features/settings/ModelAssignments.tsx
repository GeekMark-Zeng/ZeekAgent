import { Field, Glyph, type IconName } from "../../../../../packages/design-system/ui";
import { useQuery } from "../../state/queries";
import { record, type RecordValue } from "../../../../../packages/client-core/records";
import { catalogModelRef, configuredModels } from "../../../../../packages/client-core/providers/model-profiles";
import { Localized } from "../../../../../packages/design-system/i18n";
import { SettingsReferencePicker } from "./SettingsReferencePicker";
import { CoordinatorModel } from "../hyperagent/CoordinatorModel";

const assignments: {
  key: string;
  parent: string;
  label: string;
  title: string;
  description: string;
  icon: IconName;
}[] = [
  {
    key: "default_model_ref",
    parent: "",
    label: "Default session model",
    title: "Session default",
    description:
      "Used when a session, agent, or workspace has not selected a model.",
    icon: "chat",
  },
  {
    key: "intent_model_ref",
    parent: "pipeline",
    label: "Intent classification model",
    title: "Understand requests",
    description: "Classifies the request before the agent starts working.",
    icon: "search",
  },
  {
    key: "summary_model_ref",
    parent: "context",
    label: "Summary model",
    title: "Summarize sessions",
    description: "Condenses earlier messages when session context grows.",
    icon: "text",
  },
];

export function ModelAssignments({
  value,
  onChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
}) {
  const providers = useQuery("listProviders");
  const options = configuredModels(providers.rows);
  return (
    <Localized>
      <section className="settings-content-stack">
        <div>
          <p className="settings-section-description">
            Choose a model for each role. Add or edit available models in
            Providers & models.
          </p>
          <p className="settings-section-description">
            These defaults apply across workspaces and only list user-level
            providers. For workspace-only models, set the workspace model in
            Settings &gt; Workspace, or choose a model in the session.
          </p>
        </div>
        {assignments.map(({ key, parent, label, title, description, icon }) => (
          <section className="settings-section-card" key={key}>
            <div className="settings-section-heading">
              <Glyph name={icon} size={18} />
              <h4>{title}</h4>
            </div>
            <p className="settings-section-description">{description}</p>
            <Field label={label}>
              <SettingsReferencePicker
                label={label}
                value={catalogModelRef(providers.rows, parent ? record(value[parent])[key] : value[key])}
                options={options}
                defaultLabel={
                  parent ? "Use session model" : "No service default"
                }
                searchLabel="Search models"
                icon="cpu"
                onChange={(next) =>
                  onChange(
                    parent
                      ? {
                          ...value,
                          [parent]: { ...record(value[parent]), [key]: next },
                        }
                      : { ...value, [key]: next },
                  )
                }
              />
            </Field>
          </section>
        ))}
        <section className="settings-section-card">
          <div className="settings-section-heading">
            <Glyph name="hyperAgent" size={18} />
            <h4>HyperAgent</h4>
          </div>
          <p className="settings-section-description">
            Applies to the next coordination decision.
          </p>
          <Field label="Coordination model">
            <CoordinatorModel />
          </Field>
        </section>
        <p className="settings-section-description">
          Memory extraction has its own model choice in Memory.
        </p>
      </section>
    </Localized>
  );
}
