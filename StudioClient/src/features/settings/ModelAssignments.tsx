import { Field } from "../../ui";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../state/records";
import { configuredModels } from "../providers/model-profiles";
import { Localized } from "../../i18n";
export function ModelAssignments({
  value,
  onChange,
}: {
  value: RecordValue;
  onChange: (value: RecordValue) => void;
}) {
  const providers = useQuery("listProviders");
  const options = configuredModels(providers.rows);
  const fields: [string, string, string][] = [
    ["default_model_ref", "", "Default conversation model"],
    ["intent_model_ref", "pipeline", "Intent classification model"],
    ["summary_model_ref", "context", "Summary model"],
  ];
  return (
    <Localized>
      <section>
        <h3>Model assignments</h3>
        <p className="muted small">
          Choose which configured model handles each task. Model definitions
          live in Providers & models.
        </p>
        {fields.map(([key, parent, label]) => {
          const selected = text(
            parent ? record(value[parent])[key] : value[key],
          );
          return (
            <Field key={key} label={label}>
              <select
                value={selected}
                onChange={(e) =>
                  onChange(
                    parent
                      ? {
                          ...value,
                          [parent]: {
                            ...record(value[parent]),
                            [key]: e.target.value || null,
                          },
                        }
                      : { ...value, [key]: e.target.value || null },
                  )
                }
              >
                <option value="">Use default model</option>
                {selected &&
                  !options.some((option) => option.value === selected) && (
                    <option value={selected}>{selected}</option>
                  )}
                {options.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
          );
        })}
        <p className="muted small">
          Memory extraction has its own model choice in Memory.
        </p>
      </section>
    </Localized>
  );
}
