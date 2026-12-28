import assert from "node:assert/strict";
import test from "node:test";
import { localModel, reply, responses } from "../providers/fixture.mjs";
import { configure, modelName, say } from "../coordination/scenario.mjs";
import { configure as addModel, model as profile, project } from "../providers/service.mjs";

async function chat(t, respond) {
  const model = await localModel(t, respond);
  const { restart } = await project(t);
  const turn = await restart(async (client) => {
    await addModel(client, model.endpoint, {
      protocol: "openai_responses",
      model_profiles: [profile("fixture", { tool_calling: true, structured_output: true })],
    });
    const epoch = await configure(client, { enabled: true, coordinator_model_ref: modelName });
    return say(client, epoch, "Just say hello. Do not delegate.");
  });
  model.check();
  assert.equal(model.calls.length, 1);
  return turn;
}

test("a conversation can return a short answer without inventing a destination or a plan", async (t) => {
  const turn = await chat(t, ({ path, body }, index) => {
    assert.equal(path, "/v1/responses");
    assert.equal(body.max_output_tokens, 128000);
    assert.equal(body.text.format.name, "ConversationDecision");
    assert.equal(body.text.format.strict, false);
    const options = body.text.format.schema.properties.decision.anyOf;
    const action = options.find((item) => item.properties.kind.enum.includes("delegate"));
    const targets = action.properties.destination.anyOf.find((field) => field.type === "string");
    assert.deepEqual(targets.enum, ["new"]);
    return responses(index, { text: JSON.stringify({ decision: { kind: "reply", text: "Hello!" } }) });
  });
  assert.equal(turn.status, "reply");
  assert.ok(!turn.objective_id);
});

for (const [status, code, param, reason] of [
  [400, "invalid_json_schema", "text.format.schema", "model_schema_rejected"],
  [400, "unsupported_value", "reasoning.effort", "model_parameter_rejected"],
  [400, "other", "unknown", "model_request_rejected"],
  [401, "invalid_api_key", null, "model_authentication_failed"],
  [403, "permission_denied", null, "model_permission_denied"],
]) {
  test("a provider refusal surfaces " + reason + " without echoing provider content or retrying", async (t) => {
    const turn = await chat(t, () => reply(status, { error: { code, param, message: "Private test message" } }));
    assert.equal(turn.status, "failed");
    assert.equal(turn.reason, reason);
    assert.doesNotMatch(JSON.stringify(turn), /Private test message/);
    assert.ok(!turn.objective_id);
  });
}
