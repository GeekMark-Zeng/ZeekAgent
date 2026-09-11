import { expect, it } from "vitest";
import { applyRequest } from "../src/features/changes/change-requests";
it("applies only accepted unapplied files with frozen target preconditions", () => {
  const result = applyRequest({ version: 7, digest: "sha256:frozen" }, [
    {
      id: "a",
      path: "a",
      decision: "accepted",
      applied: false,
      before_state: { kind: "file", digest: "sha256:before" },
    },
    { id: "b", path: "b", decision: "rejected" },
    { id: "c", path: "c", decision: "accepted", applied: true },
  ]);
  expect(result.selection.file_ids).toEqual(["a"]);
  expect(result.expected_target_states).toEqual({
    a: { kind: "file", digest: "sha256:before" },
  });
  expect(result.expected_version).toBe(7);
});
it("requires both original and destination states when applying a rename", () => {
  expect(
    applyRequest({ version: 1, digest: "d" }, [
      {
        id: "r",
        path: "new",
        old_path: "old",
        decision: "accepted",
        before_state: { kind: "file", digest: "before" },
      },
    ]).expected_target_states,
  ).toEqual({ old: { kind: "file", digest: "before" }, new: null });
});
it("does not treat pending files as accepted", () => {
  expect(() =>
    applyRequest({ version: 1 }, [{ id: "p", decision: "pending" }]),
  ).toThrow("Accept at least one");
});
