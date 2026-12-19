import type { OperationId } from "./operation-types";
import { record } from "../../packages/client-core/records";
import { modelProfileIssues } from "./model-rules";
import { getOperation } from "./schema-values";
import { validators } from "./validators";

export * from "./schema-values";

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
