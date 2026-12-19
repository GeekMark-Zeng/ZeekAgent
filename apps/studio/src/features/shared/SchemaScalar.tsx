import { useContext } from "react";
import { type Schema } from "../../../../../packages/client-core/settings/schema-values";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text } from "../../../../../packages/client-core/records";
import { Field, Toggle } from "../../../../../packages/design-system/ui";
import { fieldHint, fieldIcon, isMultiline } from "./schema-presentation";
import { SchemaSelect } from "./SchemaSelect";
import { ResourceInput, ResourceInputs } from "./ResourceInputs";

export type SchemaMember = {
  key: string;
  parent?: string;
  required: boolean;
  inherited?: boolean;
  dormant?: boolean;
};

export function SchemaScalar({
  schema,
  value,
  label,
  member,
  sensitive,
  onChange,
}: {
  schema: Schema;
  value: unknown;
  label: string;
  member?: SchemaMember;
  sensitive: boolean;
  onChange: (value: unknown) => void;
}) {
  const t = useTranslation();
  const key = member?.key ?? "";
  const required = member?.required || undefined;
  const optional = !!member && !required;
  const inherited = !!member?.inherited;
  const builtinName = member?.parent === "AgentDefinition" && key === "name" && inherited;
  const hasDefault = !inherited && schema.default != null;
  const unset = inherited
    ? "Inherited"
    : hasDefault
      ? String(schema.default)
      : member?.parent?.endsWith("Patch")
        ? "Leave unchanged"
        : "Choose…";
  const placeholder = t(
    value === null
      ? "None"
      : builtinName
        ? "Choose or enter a built-in agent name"
        : inherited && optional
          ? value === ""
            ? "Explicitly empty"
            : "Inherited"
          : fieldHint(key, member?.parent) ||
            (hasDefault && String(schema.default)) ||
            (optional ? "Optional" : ""),
  );
  const attempted = useContext(ResourceInputs)?.showErrors;
  const missing =
    required &&
    !member?.dormant &&
    attempted &&
    (value === undefined || (value === "" && Number(schema.minLength) > 0));
  const inputProps = {
    "aria-label": t(label),
    "aria-required": required,
    "aria-invalid": missing || undefined,
    placeholder,
  };
  const fixed = schema.const !== undefined;
  const boolean = schema.type === "boolean";
  const optionLabel = (entry: unknown) => {
    if (boolean) return entry ? "Enabled" : "Disabled";
    if (key === "conflict_policy" && entry === "rename") return "Rename on conflict";
    if (key === "conflict_policy" && entry === "reject") return "Reject conflicts";
    if (member?.parent === "AgentDefinition") {
      if (entry === "main") return "Main agent";
      if (entry === "sub") return "Subagent";
      if (entry === "full") return "Full access";
    }
    return String(entry);
  };
  if (boolean && ((typeof schema.default === "boolean" && !inherited) || member?.required)) {
    const enabled = (value ?? schema.default) === true;
    return (
      <Field label={label}>
        <div className="schema-switch">
          <Toggle label={label} checked={enabled} onChange={() => onChange(!enabled)} />
          <span>{enabled ? "Enabled" : "Disabled"}</span>
        </div>
      </Field>
    );
  }
  if (fixed && !optional)
    return (
      <Field label={label}>
        <input aria-label={t(label)} value={String(schema.const)} readOnly />
      </Field>
    );
  if (boolean || fixed || Array.isArray(schema.enum)) {
    const values: unknown[] = boolean ? [true, false] : fixed ? [schema.const] : (schema.enum as unknown[]);
    const selected = values.includes(value);
    const empty = key === "extends" ? "Standalone" : value === null ? "None" : unset;
    return (
      <Field label={label}>
        <SchemaSelect
          label={label}
          icon={fieldIcon(key)}
          value={selected ? JSON.stringify(value) : "__unset"}
          onChange={(next) => onChange(next === "__unset" ? undefined : JSON.parse(next))}
          options={[
            ...(!selected || optional
              ? [
                  {
                    value: "__unset",
                    label:
                      hasDefault && !inherited
                        ? t("Default") + " · " + t(optionLabel(schema.default))
                        : empty,
                  },
                ]
              : []),
            ...values.map((item) => ({
              value: JSON.stringify(item),
              label: optionLabel(item),
              disabled: inherited && key === "type" && item === "sub",
            })),
          ]}
        />
      </Field>
    );
  }
  if (schema.type === "integer" || schema.type === "number")
    return (
      <Field label={label}>
        <input
          {...inputProps}
          type="number"
          min={typeof schema.minimum === "number" ? schema.minimum : undefined}
          max={typeof schema.maximum === "number" ? schema.maximum : undefined}
          step={schema.type === "integer" ? 1 : "any"}
          value={typeof value === "number" ? value : ""}
          onChange={(event) => onChange(event.target.value === "" ? undefined : Number(event.target.value))}
        />
      </Field>
    );
  const multiline = !sensitive && isMultiline(label, schema);
  const compact =
    key === "description" &&
    (member?.parent?.startsWith("McpServer") || member?.parent?.startsWith("Workflow"));
  return (
    <Field label={label} hint={missing ? "This field is required." : undefined}>
      {multiline ? (
        <textarea
          {...inputProps}
          className={compact ? "schema-short-text" : undefined}
          rows={compact ? 1 : key === "description" ? 2 : 4}
          value={text(value)}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <ResourceInput
          {...inputProps}
          field={builtinName ? "builtin_name" : key}
          type={sensitive ? "password" : "text"}
          autoComplete={sensitive ? "new-password" : "off"}
          value={text(value)}
          choose={onChange}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}
