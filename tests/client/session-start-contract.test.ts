import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { expect, it } from "vitest";
import { getOperation, validateBody } from "../../packages/client-core/settings/schema-tools";
import { CoreApi } from "../../packages/client-core/api";

const message = {
  workspace_id: null,
  execution_mode: "trusted_local",
  input: { content_blocks: [{ type: "text", text: "Inspect the project" }] },
};

it("requires first input and rejects the removed client-provided title", () => {
  expect(validateBody("createSessionFromMessage", message)).toEqual([]);
  expect(
    validateBody("createSessionFromMessage", { ...message, title: "Old title" })
      .length,
  ).toBeGreaterThan(0);
  const { input: _, ...empty } = message;
  expect(
    validateBody("createSessionFromMessage", empty).length,
  ).toBeGreaterThan(0);
  expect(getOperation("createSessionFromMessage").path).toBe(
    "/api/v1/sessions",
  );
});

it("accepts unbound image artifacts and specialist mentions for the first message", () => {
  expect(
    validateBody("createSessionFromMessage", {
      ...message,
      input: {
        content_blocks: [
          { type: "image", artifact_id: "image-id", detail: "auto" },
        ],
        attachments: ["image-id"],
        mentioned_agents: ["code-reviewer"],
      },
    }),
  ).toEqual([]);
});

it("keeps title usage separate, preserves unknown values, and clears it on connection change", () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const result = {
    session: { id: "s1", title: "Server title", version: 1 },
    run: { run_id: "r1", version: 7 },
    title_usage: {
      input_tokens: null,
      output_tokens: null,
      total_tokens: null,
    },
  };
  expect(api.acceptSessionStart(result)).toEqual(result.session);
  expect(
    api.snapshot(api.key("getSession", { path: { session_id: "s1" } })).data,
  ).toEqual(result.session);
  expect(api.sessionStart("s1")?.title_usage).toEqual(result.title_usage);
  expect(api.sessionStart("s1")?.run).toEqual(result.run);
  api.clear();
  expect(api.sessionStart("s1")).toBeUndefined();
});
