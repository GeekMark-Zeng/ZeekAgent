import {
  operations,
  defaultValue,
  editableValues,
  getOperation,
  resolveSchema,
  type Operation,
} from "../../../../../packages/client-core/settings/schema-values";
import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import type { ActionDialog } from "../../state/client-context";
import { record, versionHeaders, type RecordValue } from "../../../../../packages/client-core/records";
export function versionReader(operation: Operation): Operation | undefined {
  if (!operation.parameters.some((parameter) => parameter.name === "If-Match"))
    return;
  return operations
    .filter(
      (candidate) =>
        candidate.method === "GET" &&
        candidate.id.startsWith("get") &&
        (candidate.path === operation.path ||
          operation.path.startsWith(candidate.path + "/")) &&
        candidate.path.includes("{"),
    )
    .sort((a, b) => b.path.length - a.path.length)[0];
}
export function scopedAction(
  id: OperationId,
  scope: Record<string, string>,
  resource?: RecordValue,
): ActionDialog {
  const operation = getOperation(id);
  const path = Object.fromEntries(
    operation.parameters
      .filter((parameter) => parameter.in === "path" && scope[parameter.name])
      .map((parameter) => [parameter.name, scope[parameter.name]]),
  );
  const query = Object.fromEntries(
    operation.parameters
      .filter((parameter) => parameter.in === "query" && scope[parameter.name])
      .map((parameter) => [parameter.name, scope[parameter.name]]),
  );
  const body = record(
    operation.method === "PATCH" && resource
      ? editableValues(operation.body, resource)
      : defaultValue(operation.body),
  );
  if (id === "patchSkill" && record(resource?.source).writable === false)
    delete body.definition;
  const props = record(resolveSchema(operation.body).properties);
  if (resource) {
    for (const [key, value] of Object.entries({
      expected_version: resource.version,
      expected_generation: resource.generation,
      action_digest: resource.action_digest,
      catalog_digest: resource.catalog_digest,
      changeset_digest: resource.digest,
      checkpoint_ref: resource.checkpoint_ref,
    })) {
      if (Object.hasOwn(props, key) && value !== undefined) body[key] = value;
    }
  }
  return {
    operation: id,
    options: {
      path,
      query,
      ...(resource ? { headers: versionHeaders(resource) } : {}),
    },
    ...(operation.body ? { initial: body } : {}),
    ...(id === "patchSkill" && record(resource?.source).writable === false
      ? { lockedFields: ["definition"] }
      : {}),
  };
}
