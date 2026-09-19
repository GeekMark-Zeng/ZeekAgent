import { describe, it, expect } from "vitest";
import {
  previewAction,
  previewBlocked,
  lockedBody,
} from "../src/features/shared/result-actions";
import { validateBody } from "../src/contracts/schema-tools";
const digest = `sha256:${"a".repeat(64)}`;
describe("reviewed operation continuations", () => {
  it("applies compression against the frozen context version rather than the preview version", () => {
    const action = previewAction(
      "compressContext",
      { preview_id: "preview", version: 1, context_version: 8 },
      { session_id: "s" },
    )!;
    expect(action.options?.headers).toEqual({ "If-Match": '"8"' });
    expect(action.initial).toEqual({
      action: "apply",
      expected_context_version: 8,
      preview_id: "preview",
    });
    expect(validateBody(action.operation, action.initial)).toEqual([]);
  });
  it("keeps the frozen fork prefix and shares current workspace files", () => {
    const action = previewAction(
      "previewFork",
      {
        preview_id: "preview",
        history_prefix_hash: digest,
        file_snapshot_ref: null,
        available_snapshot_ids: ["files-1"],
      },
      { session_id: "s" },
    )!;
    expect(action.initial).toEqual({
      preview_id: "preview",
      history_prefix_hash: digest,
      file_snapshot_ref: null,
      title: "",
    });
    expect(action.fieldChoices?.file_snapshot_ref).toEqual([null]);
    expect(action.lockedFields).toContain("file_snapshot_ref");
    expect(validateBody(action.operation, action.initial)).toEqual([]);
  });
  it("replays the source run with the preview version, generation and impact digest", () => {
    const ref = {
      thread_id: "t",
      checkpoint_ns: "",
      checkpoint_id: "c",
      graph_version: "g",
      config_digest: digest,
    };
    const action = previewAction(
      "previewResume",
      {
        preview_id: "preview",
        source_run_id: "original",
        source_version: 12,
        checkpoint_generation: 2,
        checkpoint_ref: ref,
        impact_digest: digest,
      },
      { run_id: "current" },
    )!;
    expect(action.options).toEqual({
      path: { run_id: "original" },
      headers: { "If-Match": '"12"' },
    });
    expect(action.initial).toMatchObject({
      action: "replay",
      expected_version: 12,
      expected_generation: 2,
      checkpoint_ref: ref,
      impact_digest: digest,
    });
    expect(validateBody(action.operation, action.initial)).toEqual([]);
  });
  it("binds installation to its reviewed plan rather than a parent resource", () => {
    const action = previewAction(
      "getInstallationPlan",
      { id: "plan", version: 4, digest },
      {},
    )!;
    expect(action.options).toEqual({
      path: { plan_id: "plan" },
      headers: { "If-Match": '"4"' },
    });
    expect(action.initial).toEqual({
      expected_version: 4,
      plan_digest: digest,
    });
  });
  it("refuses expired or still unapproved previews", () => {
    expect(
      previewBlocked(
        { expires_at: "2026-01-01T00:00:00Z" },
        Date.parse("2026-01-02"),
      ),
    ).toContain("expired");
    expect(previewBlocked({ status: "awaiting_approval" })).toContain(
      "approvals",
    );
    expect(previewBlocked({ status: "approved" })).toBe("");
  });
  it("keeps the source run generation when replaying an older checkpoint", () => {
    const action = previewAction(
      "previewResume",
      {
        preview_id: "p",
        source_run_id: "r",
        source_version: 12,
        checkpoint_generation: 2,
        checkpoint_ref: {},
        impact_digest: digest,
      },
      { run_id: "r" },
      { expected_generation: 5 },
    )!;
    expect(action.initial).toMatchObject({ expected_generation: 5 });
  });
  it("prevents edited confirmation fields from changing reviewed semantics", () => {
    expect(
      lockedBody(
        { preview_id: "changed", visibility: "public", credential_ref: "key" },
        { preview_id: "original", visibility: "secret" },
        ["preview_id", "visibility"],
      ),
    ).toEqual({
      preview_id: "original",
      visibility: "secret",
      credential_ref: "key",
    });
  });
});
