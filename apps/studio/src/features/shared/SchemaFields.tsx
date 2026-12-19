import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import {
  defaultValue,
  editableSchema,
  resolveSchema,
  conditionalSchema,
  humanize,
  variants,
  type Schema,
} from "../../../../../packages/client-core/settings/schema-values";
import { record, text } from "../../../../../packages/client-core/records";
import { Button, Field, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { SchemaScalar, type SchemaMember } from "./SchemaScalar";
import { ChoiceList, TextList, TextMap } from "./SchemaCollections";
import {
  fieldHint,
  fieldIcon,
  fieldWidth,
  formSections,
  optionName,
  referenceName,
  scopedWorkspace,
} from "./schema-presentation";
import { SchemaSelect } from "./SchemaSelect";
import { ResourceInputs } from "./ResourceInputs";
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
  const [draft, setDraft] = useState(() => JSON.stringify(value ?? {}, null, 2));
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
            event.currentTarget.setCustomValidity(t("Enter valid JSON."));
          }
        }}
      />
      {error && <small role="alert">{error}</small>}
    </Field>
  );
}

interface Props {
  schema: unknown;
  value: unknown;
  onChange: (value: unknown) => void;
  label?: string;
  depth?: number;
  sensitive?: boolean;
  kind?: string;
  member?: SchemaMember;
  discriminator?: string;
  firstField?: ReactNode;
  json?: boolean;
}

function VariantFields({
  choices,
  schema,
  kind,
  value,
  onChange,
  label,
  member,
  sensitive,
  depth,
}: Props & { choices: Schema[]; schema: Schema; depth: number; label: string }) {
  const [choice, setChoice] = useState(0);
  const resources = useContext(ResourceInputs);
  const discriminator = text(record(schema.discriminator).propertyName);
  const current = record(value);
  const selected = choices.findIndex((candidate) =>
    Object.entries(record(candidate.properties)).some(([key, field]) => {
      if (discriminator && key !== discriminator) return false;
      const resolved = resolveSchema(field);
      return (
        (resolved.const !== undefined && resolved.const === current[key]) ||
        ((key === discriminator || ["type", "transport", "kind"].includes(key)) &&
          Array.isArray(resolved.enum) &&
          resolved.enum.includes(current[key]))
      );
    }),
  );
  const index = selected >= 0 ? selected : choices[choice] ? choice : 0;
  const references = Array.isArray(schema.oneOf) ? schema.oneOf : schema.anyOf;
  const active = choices[index];
  const transport = kind === "McpConnectionConfig";
  const tags = choices.flatMap((candidate, i) => {
    const fields = record(candidate.properties);
    const tag = [discriminator, "type", "transport", "kind"]
      .filter(Boolean)
      .map((key) => resolveSchema(fields[key]))
      .find((field) => field.const !== undefined || Array.isArray(field.enum));
    const values = Array.isArray(tag?.enum) ? tag.enum.map(String) : [text(tag?.const)];
    if (transport) return values.map((entry) => ({ value: entry, label: optionName(entry), index: i }));
    const translateTag = kind === "McpAuthConfig" || kind === "SourceReference";
    const name =
      text(candidate.title) ||
      (translateTag ? optionName(values[0]) : values.join(" / ")) ||
      (sensitive && member?.key === "secret"
        ? i === 0
          ? "Secret text"
          : "OAuth tokens"
        : "Option " + (i + 1));
    return [{ value: String(i), label: name, index: i }];
  });
  const labelText = transport
    ? "Transport"
    : kind === "CredentialCreate" && label === "Configuration"
      ? "Credential source"
      : sensitive && member?.key === "secret"
        ? "Secret format"
        : kind === "SourceReference"
          ? "Import source"
          : label;
  const change = (option: string) => {
    const nextIndex = tags.find((item) => item.value === option)?.index;
    if (nextIndex === undefined) return;
    if (index === nextIndex && value != null && !transport) return;
    const next = defaultValue(choices[nextIndex]);
    setChoice(nextIndex);
    if (transport) {
      onChange({ ...record(nextIndex === selected ? value : next), transport: option });
    } else if (sensitive && discriminator === "source" && current.write_scope) {
      // Keep the credential identity, never carry a secret into a different storage type.
      const { kind, write_scope } = current;
      onChange({ ...record(next), kind, write_scope });
    } else onChange(next);
  };
  const branch = Array.isArray(references) ? referenceName(references[index]) : undefined;
  const selectedTag = resolveSchema(record(active.properties)[discriminator]);
  const hiddenTag = transport || selectedTag.const !== undefined ? discriminator : "";
  const mutate = (next: unknown) => {
    // A previously omitted group must include its fixed tag on the first keystroke.
    if (selected < 0 && hiddenTag && !Object.hasOwn(record(next), hiddenTag))
      onChange({ ...record(defaultValue(active)), ...record(next) });
    else onChange(next);
  };
  const selector = (
    <Field label={labelText}>
      <SchemaSelect
        label={labelText}
        icon={fieldIcon(member?.key || discriminator)}
        value={transport ? text(current.transport, "stdio") : index}
        onChange={change}
        options={tags}
      />
    </Field>
  );
  return (
    <div className="schema-variant">
      {!transport && selector}
      <SchemaFields
        key={index}
        schema={active}
        kind={branch}
        value={value}
        onChange={mutate}
        label={label}
        depth={depth + 1}
        sensitive={sensitive}
        discriminator={hiddenTag}
        firstField={transport ? selector : undefined}
      />
      {kind === "SourceReference" && resources?.importActions}
    </div>
  );
}

function SchemaObject({
  schema,
  kind,
  value,
  onChange,
  label,
  discriminator,
  depth,
  sensitive,
  member,
  json,
  firstField,
}: Props & { schema: Schema; depth: number; label: string }) {
  const t = useTranslation();
  const [manual, setManual] = useState(false);
  const current = record(value);
  const props = record(schema.properties);
  const required = Array.isArray(schema.required) ? schema.required : [];
  const sections = formSections(kind, schema, current, discriminator);
  const inherited =
    (kind === "AgentDefinition" && current.extends === "builtin") ||
    (kind === "DelegationPolicy" && !!member?.inherited && value === undefined);
  const scoped = scopedWorkspace(schema);
  const update = (key: string, next: unknown) => {
    const changed = { ...current };
    if (next === undefined) delete changed[key];
    else changed[key] = next;
    if (scoped && key === "scope" && next !== "workspace") delete changed.workspace_id;
    if (kind === "DelegationPolicy" && next === undefined && !Object.keys(changed).length)
      onChange(undefined);
    else onChange(changed);
  };
  const raw = manual || json || !Object.keys(props).length || depth > 4;
  if (raw && record(schema.additionalProperties).type === "string" && !Object.keys(props).length)
    return (
      <div className="schema-collection">
        <span>{t(label)}</span>
        <TextMap
          value={value}
          onChange={onChange}
          label={label}
          environment={member?.key === "env" && member.parent === "StdioConnectionConfig"}
        />
      </div>
    );
  if (raw)
    return (
      <div className="schema-json">
        <JsonEditor value={value} onChange={onChange} label={label} />
        {manual && (
          <button
            className="text-link"
            type="button"
            onClick={(event) => {
              const editor = event.currentTarget.parentElement?.querySelector("textarea");
              if (editor?.reportValidity() !== false) setManual(false);
            }}
          >
            {t("Use form")}
          </button>
        )}
      </div>
    );
  if (!sections.length) return null;
  const heading = depth === 0 && json === undefined && !sensitive;
  const nested =
    member &&
    kind !== "WriteScope" &&
    (member.key !== "definition" || !member.required) &&
    member.key !== "delegation";
  return (
    <div className="schema-object" data-shape={kind}>
      {heading && (
        <div className="schema-heading">
          <strong>{t(label)}</strong>
          <IconButton icon="code" type="button" label="Edit JSON" onClick={() => setManual(true)} />
        </div>
      )}
      {nested && <strong className="schema-nested-title">{t(label)}</strong>}
      {sections.map(({ title, icon, fields }, i) => (
        <section key={title || i} className="schema-group">
          {title && (
            <h3 className="schema-group-title">
              {icon && <Glyph name={icon} size={16} />}
              {t(title)}
            </h3>
          )}
          <div className="schema-grid">
            {i === 0 && firstField && (
              <div className="schema-cell" data-required>
                {firstField}
              </div>
            )}
            {fields.map((key) => {
              const field = props[key];
              const active = Object.hasOwn(current, key);
              const name = key === "enabled"
                ? kind === "DelegationPolicy" ? "Delegation" : "Activation"
                : humanize(key);
              const info = {
                key,
                parent: kind,
                inherited,
                required: required.includes(key),
                dormant: member?.dormant || (!!member && !member.required && !value),
              };
              const nullable = acceptsNull(resolveSchema(field));
              const reset = active && !info.required && key !== "extends";
              const width = fieldWidth(kind, key, field, name, fields.length);
              const description =
                key === "trusted_host" && kind === "StdioConnectionConfig"
                  ? "Isolated sessions also need explicit host approval."
                  : key === "env" && kind === "StdioConnectionConfig"
                    ? "Environment reference, not a persisted secret value."
                    : text(record(field).description);
              return (
                <div
                  key={key}
                  className={"schema-cell schema-" + width}
                  data-field={key}
                  data-required={info.required || undefined}
                >
                  <SchemaFields
                    schema={field}
                    member={info}
                    value={current[key]}
                    label={name}
                    depth={depth + 1}
                    sensitive={
                      !!record(field).writeOnly ||
                      (sensitive &&
                        ["value", "secret", "token", "access_token", "refresh_token"].includes(key))
                    }
                    onChange={(next) => update(key, next)}
                  />
                  {description && <p className="field-hint">{t(description)}</p>}
                  {(reset || nullable) && (
                    <div className="schema-field-actions" role="group" aria-label={t(name)}>
                      {nullable && current[key] !== null && (
                        <IconButton
                          type="button"
                          icon="minus"
                          label="Set to none"
                          onClick={() => update(key, null)}
                        />
                      )}
                      {reset && (
                        <IconButton
                          type="button"
                          icon="history"
                          label="Leave unchanged"
                          onClick={() => update(key, undefined)}
                        />
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
}

function acceptsNull(source: Schema) {
  return (
    (Array.isArray(source.type) && source.type.includes("null")) ||
    variants(source).some((variant) => variant.type === "null")
  );
}

function SchemaArray({
  schema,
  value,
  label,
  member,
  onChange,
  depth,
  sensitive,
}: Props & {
  schema: Schema;
  label: string;
  depth: number;
}) {
  const t = useTranslation();
  const items = Array.isArray(value) ? value : [];
  const item = editableSchema(schema.items);
  const maximum = typeof schema.maxItems === "number" ? schema.maxItems : undefined;
  const choices = item.enum;
  const multi =
    schema.uniqueItems === true && Array.isArray(choices) && choices.every((v) => typeof v === "string");
  const plain = item.type === "string" && !choices && item.const === undefined;
  const add = () => onChange([...items, defaultValue(schema.items)]);
  return (
    <div className="schema-collection" role="group" aria-label={t(label)}>
      <span>{t(label)}</span>
      {multi ? (
        <ChoiceList options={choices} label={label} value={value} onChange={onChange} />
      ) : plain ? (
        <TextList
          label={label}
          value={value}
          onChange={onChange}
          reference={
            member?.parent === "AgentDefinition" && (member.key === "tools" || member.key === "skills")
              ? member.key
              : member?.parent === "DelegationPolicy"
                ? "template_refs"
                : undefined
          }
          required={member?.required}
          maximum={maximum}
          placeholder={member?.inherited ? "Inherited" : fieldHint(member?.key ?? "")}
        />
      ) : (
        <>
          {items.map((entry, index) => (
            <div className="schema-array-item" key={index}>
              <SchemaFields
                schema={schema.items}
                value={entry}
                label={label + " " + (index + 1)}
                depth={depth + 1}
                sensitive={sensitive}
                onChange={(next) => onChange(items.map((v, i) => (i === index ? next : v)))}
              />
              <IconButton
                type="button"
                icon="trash"
                label="Remove item"
                onClick={() => onChange(items.filter((_, i) => i !== index))}
              />
            </div>
          ))}
          {(maximum === undefined || maximum > items.length) && (
            <Button type="button" icon="plus" iconOnly={false} onClick={add}>
              Add item
            </Button>
          )}
        </>
      )}
    </div>
  );
}

export function SchemaFields({
  schema: raw,
  value,
  onChange,
  label = "Configuration",
  depth = 0,
  sensitive = false,
  member,
  kind = referenceName(raw),
  discriminator,
  json,
  firstField,
}: Props) {
  const schema = conditionalSchema(editableSchema(raw), value);
  const source = resolveSchema(raw);
  const choices = variants(schema).filter((option) => option.type !== "null");
  const props = record(schema.properties);
  const nullable = acceptsNull(source);
  if (json) return <JsonEditor value={value} onChange={onChange} label={label} />;
  if (
    kind === "ModelProfile" ||
    (Object.hasOwn(props, "context_window_tokens") &&
      !Object.hasOwn(props, "model_profiles") &&
      Object.hasOwn(props, "reasoning_effort_levels"))
  )
    return (
      <ModelProfileFields
        value={value}
        onChange={(model) => onChange({ ...model, capability_source: "declared" })}
      />
    );
  const shared = { schema, value, onChange, label, depth, sensitive, member, kind };
  let control;
  if (choices.length && depth <= 5) control = <VariantFields {...shared} choices={choices} />;
  else if (schema.type === "object" || schema.properties)
    control = <SchemaObject {...shared} discriminator={discriminator} json={json} firstField={firstField} />;
  else if (schema.type === "array" && depth <= 5) control = <SchemaArray {...shared} />;
  else if ((!schema.type && !schema.format && !schema.enum && schema.const === undefined) || depth > 5)
    control = <JsonEditor value={value} onChange={onChange} label={label} />;
  else control = <SchemaScalar {...shared} />;
  if (!member && nullable) {
    const empty = value === null || value === undefined;
    const inner = { ...schema };
    delete inner.default;
    return (
      <Localized>
        <div className="nullable-field">
          {control}
          <button
            className="text-link"
            type="button"
            onClick={() => onChange(empty ? defaultValue(inner) : null)}
          >
            {empty ? "Set value" : "Set to none"}
          </button>
        </div>
      </Localized>
    );
  }
  return control;
}
