import { test } from "node:test";
import assert from "node:assert/strict";
import { verifyRoutes, verifyService } from "../../tooling/development/service-inventory.mjs";

test("the reviewed service extensions preserve the original public contract", () => {
  assert.deepEqual(verifyService(), {
    paths: 196, operations: 243, schemas: 546, events: 42, checkedBinary: false,
  });
});

const route = { method: "get", path: "/a", id: "readA" };
const expected = { "GET /a": "readA owner hash" };
test("a route substitution cannot be hidden by matching the operation count", () => {
  assert.throws(() => verifyRoutes([{ ...route, id: "writeB" }], expected), /Unknown registration/);
});
test("a duplicate registration is rejected even when all expected operations are present", () => {
  assert.throws(() => verifyRoutes([route, route], expected), /Duplicate route/);
});
test("an absent registration is rejected", () => {
  assert.throws(() => verifyRoutes([], expected), assert.AssertionError);
});
