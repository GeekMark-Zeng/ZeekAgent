import { useId } from "react";
import { Field, Toggle } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { resolveSchema } from "../../../../../packages/client-core/settings/schema-values";
import { schemas } from "../../../../../packages/client-sdk/generated/schemas";
import { MenuSelect } from "../shared/MenuSelect";
import { SchemaFields } from "../shared/SchemaFields";

export interface SettingSpec {
  path: string;
  label: string;
  hint?: string;
  unit?: string;
  scale?: number;
  choices?: [string, string][];
}
const groups: Record<string, string> = {
  limits: "Limits",
  pipeline: "PipelineSettings",
  context: "ContextSettings",
  memory: "MemorySettings",
  search: "SearchSettings",
  permissions: "ToolPermissionSettings",
  working_copies: "WorkingCopySettings",
  forks: "ForkSettings",
  exports: "ExportSettings",
  installations: "InstallationSettings",
};
function fieldSchema(path: string) {
  const [group, ...keys] = path.split(".");
  if (!keys.length)
    return resolveSchema(
      record(record(schemas.ServiceSettings).properties)[group] ??
        record(record(schemas.WorkspaceConfigurationPatch).properties)[group],
    );
  let schema = resolveSchema(schemas[groups[group]]);
  for (const key of keys)
    schema = resolveSchema(record(schema.properties)[key]);
  return schema;
}
export function settingValue(value: RecordValue, path: string): unknown {
  return path
    .split(".")
    .reduce<unknown>((current, key) => record(current)[key], value);
}
export function updateSetting(
  value: RecordValue,
  path: string,
  next: unknown,
): RecordValue {
  const [key, ...rest] = path.split(".");
  return {
    ...value,
    [key]: rest.length
      ? updateSetting(record(value[key]), rest.join("."), next)
      : next,
  };
}

export function SettingControl({
  spec,
  value,
  onChange,
}: {
  spec: SettingSpec;
  value: RecordValue;
  onChange: (value: RecordValue) => void;
}) {
  const t = useTranslation();
  const id = useId();
  const source = fieldSchema(spec.path);
  const variants = Array.isArray(source.anyOf)
    ? source.anyOf.map((variant) => resolveSchema(variant))
    : [];
  const nullable = variants.some((variant) => variant.type === "null");
  const schema = variants.find((variant) => variant.type !== "null") ?? source;
  const raw = settingValue(value, spec.path);
  const current = raw === undefined ? source.default : raw;
  const update = (next: unknown) =>
    onChange(updateSetting(value, spec.path, next));
  if (schema.type === "boolean")
    return (
      <Localized>
        <div className="settings-toggle-row">
          <div>
            <strong>{spec.label}</strong>
            {spec.hint && <p>{spec.hint}</p>}
          </div>
          <Toggle
            label={spec.label}
            checked={current === true}
            onChange={() => update(current !== true)}
          />
        </div>
      </Localized>
    );
  if (schema.type === "array" && nullable)
    return (
      <Localized>
        <div className="settings-control settings-control-wide">
          <Field label={spec.label}>
            <MenuSelect
              label={spec.label}
              icon="shield"
              className="settings-picker"
              panelWidth="trigger"
              value={Array.isArray(current) ? "listed" : "all"}
              options={[
                { value: "all", label: t("All registered tools"), icon: null },
                { value: "listed", label: t("Only listed tools"), icon: null },
              ]}
              onChange={(mode) => update(mode === "all" ? null : [])}
            />
          </Field>
          {Array.isArray(current) && (
            <Field
              label="Allowed tool names"
              hint="An empty list blocks every tool. Enter one name per line."
            >
              <textarea
                aria-label={t("Allowed tool names")}
                rows={3}
                value={current.join("\n")}
                onChange={(event) =>
                  update([
                    ...new Set(
                      event.target.value
                        .split("\n")
                        .filter((line) => line.trim()),
                    ),
                  ])
                }
              />
            </Field>
          )}
        </div>
      </Localized>
    );
  if (schema.type === "array" && record(schema.items).type !== "string")
    return (
      <div className="settings-control settings-control-wide">
        <SchemaFields
          schema={source}
          value={current}
          label={spec.label}
          onChange={update}
        />
      </div>
    );
  let control;
  if (Array.isArray(schema.enum)) {
    const options = (
      spec.choices ??
      schema.enum.map(
        (item) => [String(item), String(item)] as [string, string],
      )
    ).map(([value, label]) => ({ value, label: t(label), icon: null }));
    if (!options.some((option) => option.value === text(current)))
      options.unshift({
        value: text(current),
        label: text(current) || t("Not configured"),
        icon: null,
      });
    control = (
      <MenuSelect
        label={spec.label}
        icon="settings"
        className="settings-picker"
        panelWidth="trigger"
        value={text(current)}
        options={options}
        onChange={update}
      />
    );
  } else if (schema.type === "number" || schema.type === "integer") {
    const scale = spec.scale ?? 1;
    control = (
      <div className="settings-number-control">
        <input
          id={id}
          aria-label={t(spec.label)}
          type="number"
          value={
            typeof current === "number"
              ? Number((current / scale).toPrecision(15))
              : ""
          }
          placeholder={nullable ? t("Model default") : undefined}
          min={
            typeof schema.minimum === "number"
              ? schema.minimum / scale
              : undefined
          }
          max={
            typeof schema.maximum === "number"
              ? schema.maximum / scale
              : undefined
          }
          step={scale !== 1 || schema.type === "number" ? "any" : 1}
          onChange={(event) => {
            const entered = event.target.value;
            const number = Number(entered) * scale;
            update(
              entered === ""
                ? null
                : schema.type === "integer"
                  ? Math.round(number)
                  : number,
            );
          }}
        />
        {spec.unit && <span>{t(spec.unit)}</span>}
      </div>
    );
  } else if (schema.type === "array") {
    control = (
      <textarea
        id={id}
        aria-label={t(spec.label)}
        rows={3}
        placeholder={
          nullable ? t("All registered tools") : t("One entry per line")
        }
        value={Array.isArray(current) ? current.join("\n") : ""}
        onChange={(event) => {
          const values = event.target.value
            .split("\n")
            .filter((line) => line.trim());
          update(nullable && !values.length ? null : values);
        }}
      />
    );
  } else {
    control = (
      <input
        id={id}
        aria-label={t(spec.label)}
        value={text(current)}
        onChange={(event) =>
          update(
            event.target.value === "" && nullable ? null : event.target.value,
          )
        }
      />
    );
  }
  return (
    <div
      className={`settings-control ${schema.type === "array" ? "settings-control-wide" : ""}`}
    >
      <Field label={spec.label} hint={spec.hint}>
        {control}
      </Field>
    </div>
  );
}
