import { validators } from "./validators";
import operationsJson from "./operations.json";
import { schemas } from "./schemas";
import type { OperationId } from "./operation-types";
import { record, type RecordValue } from "../state/records";
import { modelProfileIssues } from "./model-rules";
export type Schema = RecordValue;
export interface Operation {
  id: OperationId;
  method: string;
  path: string;
  group: string;
  summary: string;
  description: string;
  parameters: Array<{
    name: string;
    in: string;
    required?: boolean;
    schema: Schema;
  }>;
  body: Schema | null;
  body_required: boolean;
  content_type: string | null;
}
export const operations = operationsJson as unknown as Operation[];
export function getOperation(id: OperationId) {
  return operations.find((o) => o.id === id)!;
}
export function resolveSchema(
  value: unknown,
  seen = new Set<string>(),
): Schema {
  let schema = record(value);
  if (typeof schema.$ref === "string") {
    if (seen.has(schema.$ref)) return { type: "object" };
    seen.add(schema.$ref);
    schema = {
      ...resolveSchema(schemas[schema.$ref.split("/").at(-1)!], seen),
      ...Object.fromEntries(
        Object.entries(schema).filter(([k]) => k !== "$ref"),
      ),
    };
  }
  if (Array.isArray(schema.allOf)) {
    const parts = schema.allOf.map((part) =>
      resolveSchema(part, new Set(seen)),
    );
    schema = {
      ...schema,
      type: "object",
      properties: Object.assign(
        {},
        schema.properties || {},
        ...parts.map((p) => p.properties || {}),
      ),
      required: [
        ...new Set([
          ...(Array.isArray(schema.required) ? schema.required : []),
          ...parts.flatMap((p) =>
            Array.isArray(p.required) ? p.required : [],
          ),
        ]),
      ],
    };
  }
  return schema;
}
export function variants(value: Schema) {
  return (
    Array.isArray(value.oneOf)
      ? value.oneOf
      : Array.isArray(value.anyOf)
        ? value.anyOf
        : []
  ).map((part) => resolveSchema(part));
}
export function editableSchema(value: unknown): Schema {
  const schema = resolveSchema(value);
  const choices = variants(schema).filter((v) => v.type !== "null");
  return choices.length === 1
    ? {
        ...choices[0],
        description: schema.description || choices[0].description,
      }
    : schema;
}
export function conditionalSchema(schema: Schema, value: unknown): Schema {
  let result = schema;
  const current = record(value);
  for (const rule of Array.isArray(schema.allOf) ? schema.allOf : []) {
    const condition = record(record(rule).if);
    if (!Object.keys(condition).length) continue;
    const required = Array.isArray(condition.required)
      ? condition.required
      : [];
    const matches =
      required.every((key) => Object.hasOwn(current, String(key))) &&
      Object.entries(record(condition.properties)).every(([key, raw]) => {
        if (!Object.hasOwn(current, key)) return true;
        const field = record(raw);
        return (
          (!Object.hasOwn(field, "const") || field.const === current[key]) &&
          (!Array.isArray(field.enum) || field.enum.includes(current[key]))
        );
      });
    const branch = resolveSchema(record(rule)[matches ? "then" : "else"]);
    result = {
      ...result,
      properties: {
        ...record(result.properties),
        ...record(branch.properties),
      },
      required: [
        ...new Set([
          ...(Array.isArray(result.required) ? result.required : []),
          ...(Array.isArray(branch.required) ? branch.required : []),
        ]),
      ],
    };
  }
  return result;
}
export function defaultValue(value: unknown, depth = 0): unknown {
  const schema = editableSchema(value);
  if (depth > 8) return null;
  if (Object.hasOwn(schema, "default")) return structuredClone(schema.default);
  if (Object.hasOwn(schema, "const")) return schema.const;
  if (Array.isArray(schema.enum)) return schema.enum[0];
  const choices = variants(schema);
  if (choices.length) return defaultValue(choices[0], depth + 1);
  if (schema.type === "object" || schema.properties) {
    return Object.fromEntries(
      (Array.isArray(schema.required) ? schema.required : [])
        .filter((key): key is string => typeof key === "string")
        .map((key) => [
          key,
          defaultValue(record(schema.properties)[key], depth + 1),
        ]),
    );
  }
  if (schema.type === "array") return [];
  if (schema.type === "boolean") return false;
  if (schema.type === "integer" || schema.type === "number")
    return typeof schema.minimum === "number" ? schema.minimum : 0;
  return "";
}
export function editableValues(schema: unknown, source: unknown) {
  const props = record(editableSchema(schema).properties);
  return Object.fromEntries(
    Object.entries(record(source)).filter(([key]) => Object.hasOwn(props, key)),
  );
}
export function validateBody(operation: OperationId, body: unknown): string[] {
  const spec = getOperation(operation);
  if (!spec.body) return [];
  if (body === undefined && !spec.body_required) return [];
  const validate = validators[operation];
  if (!validate) return [];
  const valid = validate(body);
  const semantic = ["createProvider", "patchProvider"].includes(operation)
    ? record(record(body).definition).model_profiles
    : undefined;
  const issues = Array.isArray(semantic)
    ? semantic.flatMap(modelProfileIssues)
    : [];
  if (valid) return issues;
  return [
    ...issues,
    ...(validate.errors || []).map(
      (error) =>
        `${error.instancePath || "/"} ${error.message || "Invalid value"}${error.params.missingProperty ? `: ${error.params.missingProperty}` : ""}`,
    ),
  ];
}
export function humanize(value: string) {
  if (value === "getWorkingCopy") return "Working directory";
  if (value === "working_copy_id" || value === "copy_id")
    return "File tracking id";
  return value
    .replace(/([a-z])([A-Z])/g, "$1 $2")
    .replaceAll("_", " ")
    .replace(/^./, (s) => s.toUpperCase());
}
