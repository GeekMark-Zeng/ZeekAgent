import { it, expect } from "vitest";
import { getOperation } from "../src/contracts/schema-tools";
import {
  scopedAction,
  versionReader,
} from "../src/features/shared/operation-context";
it("reads the target resource rather than its parent for versioned actions", () => {
  expect(versionReader(getOperation("setBreakpoints"))?.id).toBe(
    "getBreakpoints",
  );
  expect(versionReader(getOperation("decideChanges"))?.id).toBe("getChangeSet");
  expect(versionReader(getOperation("createChangeSet"))?.id).toBe(
    "getWorkingCopy",
  );
});
it("prefills current control versions and applies only declared scope filters", () => {
  const action = scopedAction(
    "previewResume",
    { run_id: "run", session_id: "session" },
    { version: 7, generation: 3, checkpoint_ref: { checkpoint_id: "c" } },
  );
  expect(action.options).toEqual({
    path: { run_id: "run" },
    query: {},
    headers: { "If-Match": '"7"' },
  });
  expect(action.initial).toEqual({
    checkpoint_ref: { checkpoint_id: "c" },
    expected_generation: 3,
  });
  expect(
    scopedAction("listApprovals", { run_id: "run", session_id: "session" })
      .options?.query,
  ).toEqual({ run_id: "run" });
});
