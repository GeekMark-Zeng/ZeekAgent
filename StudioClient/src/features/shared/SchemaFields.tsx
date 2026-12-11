import { useEffect, useRef, useState } from "react";
import {
  defaultValue,
  editableSchema,
  resolveSchema,
  conditionalSchema,
  humanize,
  variants,
  type Schema,
} from "../../contracts/schema-values";
import { record, text } from "../../state/records";
import { Field, IconButton } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { SchemaSelect } from "./SchemaSelect";
import { HighlightedTextarea } from "./HighlightedTextarea";
import { ModelProfileFields } from "../providers/ModelProfileFields";

function JsonEditor({
  value,
  onChange,
  label,
}: {
  value: unknown;
  onChange: (value: unknown) => void;
  label: string;
}) {
  const t = useTranslation();
  const [draft, setDraft] = useState(() =>
    JSON.stringify(value ?? {}, null, 2),
  );
  const [error, setError] = useState("");
  const serialized = JSON.stringify(value ?? {});
  const committed = useRef(serialized);
  const input = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (committed.current === serialized) return;
    committed.current = serialized;
    setDraft(JSON.stringify(value ?? {}, null, 2));
    setError("");
    input.current?.setCustomValidity("");
  }, [serialized]);
  return (
    <Field label={label}>
      <HighlightedTextarea
        ref={input}
        aria-label={t(label)}
        className="code-editor"
        rows={7}
        value={draft}
        onChange={(event) => {
          setDraft(event.target.value);
          try {
            const parsed = JSON.parse(event.target.value);
            committed.current = JSON.stringify(parsed);
            onChange(parsed);
            setError("");
            event.currentTarget.setCustomValidity("");
          } catch {
            setError("Enter valid JSON.");
            event.currentTarget.setCustomValidity("Enter valid JSON.");
          }
        }}
      />
      {error && <small role="alert">{error}</small>}
    </Field>
  );
}
export function SchemaFields({
  schema: raw,
  value,
  onChange,
  label = "Configuration",
  depth = 0,
  sensitive = false,
  nullableHandled = false,
}: {
  schema: unknown;
  value: unknown;
  onChange: (value: unknown) => void;
  label?: string;
  depth?: number;
  sensitive?: boolean;
  nullableHandled?: boolean;
}) {
  const schema = conditionalSchema(editableSchema(raw), value);
  const choices = variants(schema);
  const [manual, setManual] = useState(false);
  const [choice, setChoice] = useState(0);
  const required = Array.isArray(schema.required) ? schema.required : [];
  const props = record(schema.properties);
  const source = resolveSchema(raw);
  if (
    record(raw).$ref === "#/components/schemas/ModelProfile" ||
    (Object.hasOwn(props, "context_window_tokens") &&
      Object.hasOwn(props, "model_profiles") === false &&
      Object.hasOwn(props, "reasoning_effort_levels"))
  )
    return (
      <ModelProfileFields
        value={value}
        onChange={(model) =>
          onChange({ ...model, capability_source: "declared" })
        }
      />
    );
  const nullable =
    (Array.isArray(source.type) && source.type.includes("null")) ||
    variants(source).some((variant) => variant.type === "null");
  if (nullable && !nullableHandled) {
    const inner = {
      ...schema,
      ...(Array.isArray(schema.type)
        ? { type: schema.type.find((type) => type !== "null") }
        : {}),
      default: undefined,
    };
    delete inner.default;
    return (
      <Localized>
        <div className="nullable-field">
          {value === null || value === undefined ? (
            <div className="schema-heading">
              <span>{label} · None</span>
              <button
                className="text-link"
                onClick={() => onChange(defaultValue(inner))}
              >
                Set value
              </button>
            </div>
          ) : (
            <>
              <SchemaFields
                schema={inner}
                value={value}
                onChange={onChange}
                label={label}
                depth={depth}
                sensitive={sensitive}
                nullableHandled
              />
              <button className="text-link" onClick={() => onChange(null)}>
                Set to none
              </button>
            </>
          )}
        </div>
      </Localized>
    );
  }
  if (choices.length) {
    const discriminator = text(record(schema.discriminator).propertyName);
    const selected = choices.findIndex((candidate) => {
      const current = record(value);
      return Object.entries(record(candidate.properties)).some(
        ([key, field]) => {
          if (discriminator && key !== discriminator) return false;
          const resolved = resolveSchema(field);
          return (
            (resolved.const !== undefined && resolved.const === current[key]) ||
            ((key === discriminator ||
              ["type", "transport", "kind"].includes(key)) &&
              Array.isArray(resolved.enum) &&
              resolved.enum.includes(current[key]))
          );
        },
      );
    });
    const index = selected >= 0 ? selected : choice;
    return (
      <Localized>
        <section className="schema-section">
          <Field label={label}>
            <SchemaSelect
              label={label}
              value={index}
              onChange={(option) => {
                setChoice(Number(option));
                const next = defaultValue(choices[Number(option)]);
                // Carry only the credential identity across storage types, never the old secret.
                if (sensitive && discriminator === "source" && record(value).write_scope) {
                  const { kind, write_scope } = record(value);
                  onChange({ ...record(next), kind, write_scope });
                } else onChange(next);
              }}
              options={choices.map((variant, i) => {
                const fields = record(variant.properties);
                const tag = [discriminator, "type", "transport", "kind"]
                  .filter(Boolean)
                  .map((key) => {
                    const field = record(fields[key]);
                    return (
                      text(field.const) ||
                      (Array.isArray(field.enum)
                        ? field.enum
                            .map((item) => text(item))
                            .filter(Boolean)
                            .join(" / ")
                        : "")
                    );
                  })
                  .find(Boolean);
                return {
                  value: i,
                  label: text(variant.title) || tag || `Option ${i + 1}`,
                };
              })}
            />
          </Field>
          <SchemaFields
            schema={choices[index] || choices[0]}
            value={value}
            onChange={onChange}
            label={label}
            depth={depth + 1}
            sensitive={sensitive}
          />
        </section>
      </Localized>
    );
  }
  if (schema.type === "object" || schema.properties) {
    if (!Object.keys(props).length || depth > 2 || manual)
      return (
        <div>
          <JsonEditor value={value} onChange={onChange} label={label} />
          {manual && (
            <button className="text-link" onClick={() => setManual(false)}>
              Use form
            </button>
          )}
        </div>
      );
    const current = record(value);
    return (
      <Localized>
        <div className="schema-object">
          <div className="schema-heading">
            <strong>{label}</strong>
            <IconButton
              icon="code"
              label="Edit JSON"
              onClick={() => setManual(true)}
            />
          </div>
          <div className="form-grid">
            {Object.entries(props).map(([key, field]) => {
              const description = text(record(field).description);
              const fieldSchema = editableSchema(field);
              const optional = !required.includes(key);
              const active = Object.hasOwn(current, key);
              return (
                <div
                  key={key}
                  className={
                    fieldSchema.type === "object" ||
                    fieldSchema.type === "array"
                      ? "schema-wide"
                      : ""
                  }
                >
                  {!active && optional ? (
                    <button
                      className="schema-add"
                      onClick={() =>
                        onChange({ ...current, [key]: defaultValue(field) })
                      }
                    >
                      + {humanize(key)}
                    </button>
                  ) : (
                    <>
                      <SchemaFields
                        schema={field}
                        value={current[key]}
                        label={humanize(key)}
                        depth={depth + 1}
                        sensitive={
                          sensitive &&
                          ["value", "secret", "token"].includes(key)
                        }
                        onChange={(next) =>
                          onChange({ ...current, [key]: next })
                        }
                      />
                      {description && (
                        <p className="field-hint">{description}</p>
                      )}
                      {optional && (
                        <button
                          className="text-link"
                          onClick={() =>
                            onChange(
                              Object.fromEntries(
                                Object.entries(current).filter(
                                  ([name]) => name !== key,
                                ),
                              ),
                            )
                          }
                        >
                          Leave unchanged
                        </button>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </Localized>
    );
  }
  if (schema.type === "array") {
    const values = Array.isArray(value) ? value : [];
    return (
      <Localized>
        <div className="schema-array">
          <div className="schema-heading">
            <strong>{label}</strong>
            <IconButton
              icon="plus"
              label="Add item"
              onClick={() => onChange([...values, defaultValue(schema.items)])}
            />
          </div>
          {values.map((item, index) => (
            <div className="schema-array-item" key={index}>
              <SchemaFields
                schema={schema.items}
                value={item}
                label={`${label} ${index + 1}`}
                depth={depth + 1}
                onChange={(next) =>
                  onChange(values.map((v, i) => (i === index ? next : v)))
                }
              />
              <IconButton
                icon="trash"
                label="Remove item"
                onClick={() => onChange(values.filter((_, i) => i !== index))}
              />
            </div>
          ))}
        </div>
      </Localized>
    );
  }
  if (schema.enum && Array.isArray(schema.enum))
    return (
      <Field label={label}>
        <SchemaSelect
          label={label}
          value={
            schema.enum.includes(value) ? JSON.stringify(value) : "__unset"
          }
          onChange={(value) =>
            onChange(value === "__unset" ? undefined : JSON.parse(value))
          }
          options={[
            ...(!schema.enum.includes(value)
              ? [{ value: "__unset", label: "Choose…" }]
              : []),
            ...schema.enum.map((item) => ({
              value: JSON.stringify(item),
              label: String(item),
            })),
          ]}
        />
      </Field>
    );
  if (schema.const !== undefined)
    return (
      <Field label={label}>
        <input value={String(schema.const)} readOnly />
      </Field>
    );
  if (schema.type === "boolean")
    return (
      <Field label={label}>
        <SchemaSelect
          label={label}
          value={String(value === true)}
          onChange={(value) => onChange(value === "true")}
          options={[
            { value: "true", label: "Enabled" },
            { value: "false", label: "Disabled" },
          ]}
        />
      </Field>
    );
  if (schema.type === "integer" || schema.type === "number")
    return (
      <Field label={label}>
        <input
          type="number"
          min={typeof schema.minimum === "number" ? schema.minimum : undefined}
          max={typeof schema.maximum === "number" ? schema.maximum : undefined}
          step={schema.type === "integer" ? 1 : "any"}
          value={typeof value === "number" ? value : ""}
          onChange={(event) =>
            onChange(
              event.target.value === ""
                ? undefined
                : Number(event.target.value),
            )
          }
        />
      </Field>
    );
  if (!schema.type && !schema.format)
    return <JsonEditor value={value} onChange={onChange} label={label} />;
  return (
    <Field label={label}>
      {text(schema.description).length > 180 ||
      [
        "Content",
        "Instructions",
        "Body",
        "Yaml",
        "Prompt",
        "System prompt",
        "Note",
        "Description",
      ].includes(label) ? (
        <textarea
          rows={4}
          value={text(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <input
          type={sensitive ? "password" : "text"}
          value={text(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}
