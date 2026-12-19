import operations from "../../../packages/client-sdk/generated/operations.json";
import { validators } from "../../../packages/client-sdk/generated/validators";
import type { ServiceRequest } from "../../../packages/client-sdk/protocol";
import { failure } from "./errors";

export function validateEndpoint(value: string): URL {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw failure("invalid_endpoint", "Enter a valid loopback service URL.");
  }
  const host = url.hostname;
  const local =
    host === "localhost" ||
    host === "[::1]" ||
    /^127(?:\.\d{1,3}){3}$/.test(host);
  if (
    !local ||
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    url.search ||
    url.hash
  )
    throw failure(
      "invalid_endpoint",
      "CoreService must use a loopback HTTP(S) origin without credentials, a path or query.",
    );
  return url;
}

export function validateIdentity(id: string) {
  if (
    typeof id !== "string" ||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)
  )
    throw failure("invalid_request_id", "A UUID request identity is required.");
}

export function prepareRequest(base: URL, input: ServiceRequest) {
  validateIdentity(input.request_id);
  const spec = operations.find((item) => item.id === input.operation);
  if (!spec)
    throw failure(
      "unknown_operation",
      "This operation is not in the CoreService contract.",
    );
  for (const [location, values] of [
    ["path", input.path],
    ["query", input.query],
    ["header", input.headers],
  ] as const) {
    if (!values || typeof values !== "object" || Array.isArray(values))
      throw failure("invalid_parameter", "Request parameters must be objects.");
    for (const name of Object.keys(values)) {
      if (
        !spec.parameters.some(
          (p) =>
            p.in === location && p.name.toLowerCase() === name.toLowerCase(),
        )
      )
        throw failure(
          "unknown_parameter",
          `Unexpected ${location} parameter: ${name}`,
        );
    }
    for (const parameter of spec.parameters.filter(
      (p) => p.in === location && p.required,
    )) {
      const key = Object.keys(values).find(
        (name) => name.toLowerCase() === parameter.name.toLowerCase(),
      );
      if (
        (!key || values[key] == null || values[key] === "") &&
        parameter.name !== "Idempotency-Key"
      )
        throw failure("missing_parameter", `${parameter.name} is required.`);
    }
  }
  const url = new URL(base);
  url.pathname = spec.path
    .split("/")
    .map((segment) => {
      if (!segment.startsWith("{")) return segment;
      const value = input.path[segment.slice(1, -1)];
      if (typeof value !== "string" || [".", ".."].includes(value))
        throw failure(
          "invalid_path",
          "Relative path segments are not resource IDs.",
        );
      return encodeURIComponent(value);
    })
    .join("/");
  for (const [name, value] of Object.entries(input.query)) {
    if (value == null) continue;
    for (const item of Array.isArray(value) ? value : [value]) {
      if (typeof item === "object" && item !== null)
        throw failure(
          "invalid_query",
          "Query values must be scalar or scalar lists.",
        );
      url.searchParams.append(name, String(item));
    }
  }
  const headers: Record<string, string> = {};
  for (const [name, value] of Object.entries(input.headers)) {
    if (typeof value !== "string" || /[\r\n\0]/.test(value))
      throw failure("invalid_parameter", "Invalid request header.");
    headers[name.toLowerCase()] = value;
  }
  if (
    spec.parameters.some((p) => p.name === "Idempotency-Key") &&
    !headers["idempotency-key"]
  )
    headers["idempotency-key"] = input.request_id;
  if (spec.body_required && input.body === undefined)
    throw failure("invalid_body", "A request body is required.");
  const validate = validators[input.operation];
  if (
    input.body !== undefined &&
    (validate ? !validate(input.body) : !spec.body)
  )
    throw failure(
      "invalid_body",
      "Request body does not match the CoreService contract.",
      {
        details: {
          errors: validate?.errors?.map(
            ({ instancePath, keyword, message }) => ({
              instancePath,
              keyword,
              message,
            }),
          ),
        },
      },
    );
  return { url, spec, headers };
}
