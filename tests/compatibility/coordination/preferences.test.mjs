import assert from "node:assert/strict";
import test from "node:test";
import contract from "../../../contracts/api/openapi/openapi.json" with { type: "json" };
import { hyper, local, schema } from "./scenario.mjs";

test("a new profile exposes the conversation and badge defaults published to clients", async () => {
  const type = "HyperNotificationPreferences";
  await local(null, async (client) => {
    const initial = schema(type, await client.get(hyper + "/notification-preferences"));
    for (const field of ["progress_in_conversation", "stage_badge"]) {
      assert.equal(initial[field], contract.components.schemas[type].properties[field].default, field);
    }
  });
});
