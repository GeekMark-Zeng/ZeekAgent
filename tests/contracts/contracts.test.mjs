import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import Ajv2020 from "ajv/dist/2020.js";
const read = async (path) =>
  JSON.parse(await readFile(new URL(path, import.meta.url), "utf8"));
const source = await read("../../contracts/api/openapi/openapi.json");
const client = await read("../../packages/client-sdk/generated/operations.json");
const examples = new Ajv2020({ strict: false, validateFormats: false });
examples.addSchema({ components: source.components }, "urn:zeek:public");
for (const [label, type, data] of [
  ["turn schema", "TurnCreate", source.components.schemas.TurnCreate.examples[0]],
  ["workspace configuration", "WorkspaceConfigurationPatch",
    source.paths["/api/v1/workspaces/{workspace_id}/configuration"].patch.requestBody.content["application/json"].example],
  ["new session", "SessionStarted", source.paths["/api/v1/sessions"].post.responses[201].content["application/json"].example],
  ["new turn", "TurnCreate",
    source.paths["/api/v1/sessions/{session_id}/turns"].post.requestBody.content["application/json"].example],
]) {
  test("the " + label + " example satisfies its public schema", () => {
    const validate = examples.getSchema("urn:zeek:public#/components/schemas/" + type);
    assert.ok(validate(data), examples.errorsText(validate.errors));
  });
}
test("the shared desktop and frontend catalog exposes exactly the service operations and methods", () => {
  const expected = Object.entries(source.paths)
    .flatMap(([path, methods]) =>
      Object.entries(methods)
        .filter(([, o]) => o.operationId)
        .map(
          ([method, o]) => `${o.operationId} ${method.toUpperCase()} ${path}`,
        ),
    )
    .sort();
  for (const registry of [client]) {
    assert.deepEqual(
      registry.map((o) => `${o.id} ${o.method} ${o.path}`).sort(),
      expected,
    );
    assert.equal(new Set(registry.map((o) => o.id)).size, expected.length);
  }
});
test("the shared catalog retains required concurrency and idempotency headers for every operation", () => {
  for (const entry of client) {
    const original = source.paths[entry.path][entry.method.toLowerCase()];
    const expected = (original.parameters || [])
      .map((p) =>
        p.$ref ? source.components.parameters[p.$ref.split("/").at(-1)] : p,
      )
      .filter((p) => p.in === "header" && p.required)
      .map((p) => p.name)
      .sort();
    assert.deepEqual(
      entry.parameters
        .filter((p) => p.in === "header" && p.required)
        .map((p) => p.name)
        .sort(),
      expected,
      entry.id,
    );
  }
});
test("All request and response schema references resolve in the service contract", () => {
  const walk = (value) => {
    if (!value || typeof value !== "object") return;
    if (value.$ref) {
      assert.match(value.$ref, /^#\//);
      assert.ok(
        value.$ref
          .split("/")
          .slice(1)
          .reduce((v, k) => v?.[k], source),
        value.$ref,
      );
    }
    for (const [key, nested] of Object.entries(value))
      if (!["example", "examples"].includes(key)) walk(nested);
  };
  walk(client);
  walk(source.paths);
});
