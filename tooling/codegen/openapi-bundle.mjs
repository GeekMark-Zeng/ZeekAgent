// Bundle the modular contract. Only local references into the contract tree
// can be expanded. A reference back to the entry remains a local pointer.
import assert from "node:assert/strict";
import { readFileSync, realpathSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, relative, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";
import { JSON_SCHEMA, Type, load, types } from "js-yaml";

// The frozen inventory distinguishes integral floats such as 1.0 from 1.
const decimal = new Type(types.float.tag, {
  kind: "scalar",
  resolve: types.float.resolve,
  construct(raw) {
    const value = types.float.construct(raw);
    if (!Number.isFinite(value)) throw new Error("Non-finite contract number");
    return Number.isSafeInteger(value) ? JSON.rawJSON(value + ".0") : value;
  },
});
const schema = JSON_SCHEMA.extend({ implicit: [decimal] });

export function openApiBundle(source) {
  const entry = realpathSync(source);
  const directory = dirname(entry);
  const documents = new Map();
  const active = new Set();
  function document(file) {
    if (!documents.has(file)) documents.set(file, load(readFileSync(file, "utf8"), { schema }));
    return documents.get(file);
  }
  function expand(value, owner) {
    if (typeof value === "string" && value.startsWith("../openapi.yaml#")) return value.slice(value.indexOf("#"));
    if (value === null || typeof value !== "object" || JSON.isRawJSON(value)) return value;
    if (Array.isArray(value)) return value.map(item => expand(item, owner));
    const result = Object.create(null);
    for (const [key, child] of Object.entries(value)) {
      if ((key !== "$ref" && key !== "x-json-event-schema") || typeof child !== "string" || child.startsWith("#")) {
        result[key] = expand(child, owner);
        continue;
      }
      const [file, fragment, rest] = child.split("#");
      assert.ok(!rest && file && (fragment === "" || fragment?.startsWith("/")), "Invalid reference " + child);
      const target = realpathSync(resolve(dirname(owner), file));
      const local = relative(directory, target);
      assert.ok(!isAbsolute(local) && local.split(sep)[0] !== "..", "External reference " + child);
      if (target === entry) {
        result[key] = "#" + fragment;
        continue;
      }
      assert.equal(key, "$ref");
      const reference = target + "#" + fragment;
      assert.ok(!active.has(reference), "Reference cycle " + child);
      active.add(reference);
      let item = document(target);
      for (const part of fragment.split("/").slice(1)) {
        const name = decodeURIComponent(part).replaceAll("~1", "/").replaceAll("~0", "~");
        assert.ok(item && Object.hasOwn(item, name), "Missing reference " + child);
        item = item[name];
      }
      Object.assign(result, expand(item, target));
      active.delete(reference);
    }
    return result;
  }
  return expand(document(entry), entry);
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
  const directory = resolve(import.meta.dirname, "../../contracts/api/openapi");
  const target = resolve(directory, "openapi.json");
  const current = JSON.stringify(openApiBundle(resolve(directory, "openapi.yaml"))) + "\n";
  if (process.argv.includes("--check")) {
    if (readFileSync(target, "utf8") !== current) throw new Error("OpenAPI bundle is stale. Run npm run contracts.");
  } else {
    writeFileSync(target, current, "utf8");
  }
}
