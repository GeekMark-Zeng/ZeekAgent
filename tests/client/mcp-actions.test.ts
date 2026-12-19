import { it, expect } from "vitest";
import {
  mcpToolAction,
  mcpConnectionInput,
  closeMcpAction,
} from "../../apps/studio/src/features/shared/McpDetails";
import { validateBody } from "../../packages/client-core/settings/schema-tools";
it("freezes the discovered tool catalog digest when changing activation", () => {
  const action = mcpToolAction({
    id: "tool",
    version: 4,
    catalog_digest: `sha256:${"a".repeat(64)}`,
    enabled: true,
  });
  expect(action.options).toEqual({
    path: { tool_id: "tool" },
    headers: { "If-Match": '"4"' },
  });
  expect(action.initial).toMatchObject({ enabled: false });
  expect(validateBody(action.operation, action.initial)).toEqual([]);
});
it("connects with the selected session execution mode and managed working copy", () => {
  expect(
    mcpConnectionInput({
      id: "session",
      execution_mode: "trusted_local",
      working_copy_id: "copy",
    }),
  ).toEqual({
    session_id: "session",
    execution_context: { mode: "trusted_local", working_copy_id: "copy" },
  });
});
it("disconnects one session connection using its own version", () => {
  expect(
    closeMcpAction({ server_id: "server", session_id: "session", version: 9 })
      .options,
  ).toEqual({
    path: { server_id: "server" },
    query: { session_id: "session" },
    headers: { "If-Match": '"9"' },
  });
});
