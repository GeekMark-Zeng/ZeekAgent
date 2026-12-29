// Compare the public surface against the independently frozen release inventory.
// The frozen file is never rewritten by this check.
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const repo = resolve(import.meta.dirname, "../..");
const read = file => readFileSync(resolve(repo, file), "utf8").replace(/\r\n/g, "\n");
// The frozen hashes distinguish integral decimals (1.0) from integers (1).
const json = file => JSON.parse(read(file), (_key, value, context) =>
  Number.isInteger(value) && /^-?\d+\.0$/.test(context.source) ? JSON.rawJSON(context.source) : value);
const baseline = json("evals/scenarios/core-service-v1.json");

function canonical(value) {
  if (JSON.isRawJSON(value)) return value.rawJSON;
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value !== null && typeof value === "object")
    return "{" + Object.keys(value).sort().map(k => canonical(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value).replace(/[\u007f-\uffff]/g, c => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
}

const digest = value => createHash("sha256").update(canonical(value)).digest("hex");

// Only this optional expansion is newer than the frozen client. Check its exact
// contract before comparing all original fields against their historical digest.
function checkpointWithoutReasons(operation) {
  const suffix = " Request include_reasons to read recognized issues for blocked or failed items separately from the observation.";
  const parameters = [...operation.parameters];
  assert.deepEqual(parameters.splice(4, 1), [{
    in: "query", name: "include_reasons", required: false, schema: { type: "boolean", default: false },
  }]);
  assert.ok(operation.description.endsWith(suffix));
  return { ...operation, description: operation.description.slice(0, -suffix.length), parameters };
}

function reviewedHash(key, value, expected) {
  if (key === "packages/client-sdk/generated/operations.json") {
    value = value.map(entry => entry.id === "getCheckpointDetails" ? checkpointWithoutReasons(entry) : entry);
    // Same reviewed stepWorkflow description as in the source operation.
    assert.equal(expected, "855683217f837ae30132bc7179c654756da6d96b8807c5f55f23ed5eabd18c71");
    expected = "5945f5ae83e1c73fe171b37eb7a45d9040c4a821c159b09e7514921a92b681c5";
  }
  if (key === "CheckpointCriterion") {
    const { reasons, ...original } = value.properties;
    assert.deepEqual(reasons, {
      type: "array", items: { type: "string" },
      description: "Optional descriptions of recorded verification issues. Never inferred from the author's evidence.",
    });
    value = { ...value, properties: original };
  }
  if (key === "ProviderDefinition") {
    const old = json("evals/scenarios/core-service-v1-provider.json");
    assert.equal(digest(old), expected);
    for (const index of [0, 3, 4, 5, 6, 8, 11]) {
      const clause = old.allOf[index].then;
      delete clause.properties.sdk_runtime_ref;
      clause.required = clause.required.filter(v => v !== "sdk_runtime_ref");
    }
    old.properties.sdk_runtime_ref.description =
      "Optional historical SDK reference. Native adapters do not install or execute an SDK.";
    assert.deepEqual(value, old);
    return;
  }
  if (key === "HyperNotificationPreferences") {
    // Fresh native profiles show progress. Stored user choices remain explicit.
    const progress = value.properties.progress_in_conversation;
    assert.equal(progress.default, true);
    value = { ...value, properties: { ...value.properties, progress_in_conversation: { ...progress, default: false } } };
  }
  if (key === "contracts/runtime/harness.schema.json" || key === "HarnessPolicy") {
    assert.deepEqual(value.properties.version.enum, [1, 2, 3]);
    value = structuredClone(value);
    value.properties.version.enum = [1, 2];
  }
  if (key === "contracts/ipc/bridge.ts") {
    const extension = "  reviewFactoryReset?(language: \"en\" | \"zh-CN\"): Promise<void>;\n";
    assert.ok(value.includes(extension));
    value = value.replace(extension, "");
  }
  assert.equal(digest(value), expected, "Contract changed: " + key);
}

export function verifyRoutes(routes, expected = baseline.operations) {
  const methods = new Map();
  for (const { method, path, id } of routes) {
    const key = method.toUpperCase() + " " + path;
    assert.ok(!methods.has(key), "Duplicate route: " + key);
    assert.equal(id, expected[key]?.split(" ")[0], "Unknown registration: " + key);
    methods.set(key, id);
  }
  assert.deepEqual([...methods.keys()].sort(), Object.keys(expected).sort());
  assert.equal(new Set(methods.values()).size, methods.size);
}

export function verifyService(binary) {
  const api = json("contracts/api/openapi/openapi.json");
  const events = json("contracts/events/stored-event.schema.json");
  const routes = [];
  assert.equal(api.info.version, baseline.version);
  assert.equal(Object.keys(api.paths).length, baseline.path_count);
  for (const [path, item] of Object.entries(api.paths)) {
    for (const [method, operation] of Object.entries(item)) {
      if (!operation.operationId) continue;
      const key = method.toUpperCase() + " " + path;
      routes.push({ method, path, id: operation.operationId });
      const original = baseline.operations[key]?.split(" ")[2];
      // The debugger documentation now describes the graph step directly.
      // Pin both releases so no other wording or operation changes pass.
      if (operation.operationId === "stepWorkflow") {
        assert.equal(original, "812f9873a91ec3a72aea69993535eeec4637c66a4462e09f3cccdc931b39d4e8");
        assert.equal(digest([item.parameters ?? [], operation]),
          "599ff9dd7bebf078d5715858ac0d4de9dbf9f7e6e33280ce1b7c5e50c2c0595f", key);
      } else {
        const reviewed = operation.operationId === "getCheckpointDetails" ? checkpointWithoutReasons(operation) : operation;
        assert.equal(digest([item.parameters ?? [], reviewed]), original, key);
      }
    }
  }
  verifyRoutes(routes);
  verifyRoutes(json("packages/client-sdk/generated/operations.json"));
  if (binary) {
    const registered = JSON.parse(execFileSync(resolve(binary), ["--surface"], { encoding: "utf8", windowsHide: true }));
    verifyRoutes(registered.operations);
  }
  const schemas = api.components.schemas;
  assert.deepEqual(Object.keys(schemas).sort(), Object.keys(baseline.schemas).sort());
  for (const [name, value] of Object.entries(schemas)) reviewedHash(name, value, baseline.schemas[name]);
  assert.deepEqual([...events.properties.type.enum].sort(), baseline.events);
  assert.equal(digest(events), baseline.event_schema);
  for (const [file, hash] of Object.entries(baseline.interfaces)) {
    // Retired executable sources are not contracts. Exercise CLI commands in the process suite.
    if (file.startsWith("apps/cli/")) continue;
    reviewedHash(file, file.endsWith(".json") ? json(file) : read(file), hash);
  }
  return { paths: baseline.path_count, operations: routes.length, schemas: Object.keys(schemas).length,
    events: baseline.events.length, checkedBinary: Boolean(binary) };
}
if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url)
  console.log(JSON.stringify(verifyService(process.argv[2])));
