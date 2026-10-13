import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const read = async (path) =>
  JSON.parse(await readFile(new URL(path, import.meta.url), "utf8"));
const source = await read("../../Docs/reference/api/openapi/openapi.json");
const client = await read("../src/contracts/operations.json");
const rust = await read("../src-tauri/contract/operations.json");
test("Rust and frontend expose exactly the service operations and methods", () => {
  const expected = Object.entries(source.paths)
    .flatMap(([path, methods]) =>
      Object.entries(methods)
        .filter(([, o]) => o.operationId)
        .map(
          ([method, o]) => `${o.operationId} ${method.toUpperCase()} ${path}`,
        ),
    )
    .sort();
  for (const registry of [client, rust]) {
    assert.deepEqual(
      registry.map((o) => `${o.id} ${o.method} ${o.path}`).sort(),
      expected,
    );
    assert.equal(new Set(registry.map((o) => o.id)).size, expected.length);
  }
});
test("Rust retains required concurrency and idempotency headers for every operation", () => {
  for (const entry of rust) {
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
        .filter((p) => p.location === "header" && p.required)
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
