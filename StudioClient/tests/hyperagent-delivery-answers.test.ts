import { afterEach, expect, it, vi } from "vitest";
import { acceptanceMarkdown } from "../src/features/hyperagent/acceptance-markdown";
import { synthesisLabel } from "../src/features/hyperagent/synthesis-status";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => vi.resetAllMocks());

const source = { kind: "delivery" as const, goal: "audit", current: true, receipt: { id: "final" } };
const reference = {
  kind: "delivery", id: "result", version: 3, digest: "sha256:original", workspace_id: "metrics",
  workspace_name: "Metrics", task_id: "measure", session_id: "session", run_id: "run", generation: 1,
};
const response = (data: unknown) => ({ data, status: 200, headers: {} });

it("explains why a coordinator decision failed its independent review", () => {
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_execution_scope" }))
    .toBe("The execution record does not support the claimed action or permission");
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_missing_requirement" }))
    .toBe("The decision omits a requested deliverable");
});

it("exports the coordinator's accepted decision and its versioned evidence", async () => {
  const proof = { status: "verified", summary: "Hold the release.", next_steps: ["Reconcile the ledger."],
    citations: ["Short by 750 cents.", "Entries are missing."].map(quote =>
      ({ quote, source: { ...reference, kind: "result" } })) };
  bridge.request.mockResolvedValue(response({ items: [{ id: "decision", requirement: "Recommend go or hold",
    state: "coordinator_verified", synthesis: proof }] }));
  const markdown = await acceptanceMarkdown(source, value => value, new AbortController().signal);
  for (const value of ["1 of 1", "HyperAgent", proof.summary, proof.next_steps[0],
    proof.citations[0].quote, reference.workspace_name, "v3", reference.digest]) expect(markdown).toContain(value);
  expect(markdown).toContain(proof.citations[1].quote);
  expect(markdown.split(reference.digest)).toHaveLength(2);
});

it("labels the decision and each follow-up with the independently checked workspace sources", async () => {
  const proof = { status: "verified", summary: "Hold release.", next_steps: ["Fix counters.", "Restore the row."],
    citations: [
      { source: reference, quote: "Counters are short.", claim_numbers: [1, 2] },
      { source: { ...reference, id: "restore", task_id: "recovery", workspace_name: "Restore" },
        quote: "A row is missing.", claim_numbers: [1, 3] },
    ] };
  bridge.request.mockResolvedValue(response({ items: [{ id: "decision", requirement: "Evaluate release",
    state: "coordinator_verified", synthesis: proof }] }));
  const markdown = await acceptanceMarkdown(source, key => key, new AbortController().signal);
  expect(markdown).toContain("Hold release. [1, 2]");
  expect(markdown).toContain("Fix counters. [1]");
  expect(markdown).toContain("Restore the row. [2]");
});

it("exports the measured result once beside its verification and excludes non-visible blocks", async () => {
  const summary = "The two computed metrics were verified.";
  const answer = "p95 was 410 ms. Four errors in 200 requests give 2%.";
  const table = "| Metric | Result |\n| --- | --- |\n| p95 | **410 ms** |";
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperDeliveryOutcomes") return response({ items: ["Compute p95", "Compute error rate"].map(
      requirement => ({ requirement, state: "local_verified", verification_summary: summary, reply: reference }),
    ) });
    expect([op, options.path]).toEqual(["getMessage", { message_id: reference.id }]);
    return response({ id: reference.id, session_id: reference.session_id, version: 3, role: "assistant",
      status: "completed", content_digest: reference.digest, content_blocks: [
        { type: "reasoning", text: "PRIVATE scratch" }, { type: "text", text: answer },
        { type: "text", text: table + "\n\n![Do not load](https://example.test/image)" },
        { type: "text", text: "PRIVATE metadata", data: { kind: "verification_summary" } },
      ] });
  });
  const markdown = await acceptanceMarkdown(source, value => value, new AbortController().signal);
  expect(markdown.split(answer)).toHaveLength(2);
  expect(markdown).toContain("> | p95 | **410 ms** |");
  expect(markdown).not.toContain("![Do not load](https:");
  expect(markdown).toContain(summary);
  expect(markdown).not.toContain("PRIVATE");
  expect(bridge.request.mock.calls.filter(([op]) => op === "getMessage")).toHaveLength(1);
});

it("never substitutes a later workspace reply or reads evidence that has become stale", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperDeliveryOutcomes") return response({ items: [
      { id: "valid", state: "local_verified", requirement: "Measure performance", reply: reference },
      { id: "revoked", state: "evidence_stale", requirement: "Check files", reply: { ...reference, id: "stale" } },
    ] });
    expect(options.path).toEqual({ message_id: reference.id });
    return response({ id: reference.id, session_id: reference.session_id, version: 4, role: "assistant",
      status: "completed", content_digest: "sha256:later", content_blocks: [{ type: "text", text: "Later reply" }] });
  });
  const markdown = await acceptanceMarkdown(source, value => value, new AbortController().signal);
  expect(markdown).toContain("Source unavailable");
  expect(markdown).toContain("Evidence needs rechecking");
  expect(markdown).not.toContain("Later reply");
});

it("exports a verified partial result for its owning run while listing the open obligation", async () => {
  const objective = { id: "audit", version: 4, requirements_revision: 2 };
  const evidence = { task_id: "measure", run_id: "run", generation: 1, message_id: "result",
    message_version: 3, message_digest: reference.digest };
  const owner = { task_id: "measure", workspace_id: "metrics", workspace_name: "Metrics" };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperRequirements") return response({ items: [
      { id: "metric", state: "local_verified", text: "Measure p95", owner_task_id: "measure",
        participants: [owner], evidence },
      { id: "open", state: "unassigned", text: "Check release order", participants: [] },
    ] });
    if (op === "getHyperTask") {
      expect(options.query).toEqual({ objective_id: "audit" });
      return response({ id: "measure", objective_id: "audit", workspace_id: "metrics", run_id: "run",
        session_id: "session", execution: { generation: 1 } });
    }
    if (op === "getMessage") return response({ id: "result", session_id: "session", version: 3, role: "assistant",
      status: "completed", content_digest: reference.digest, content_blocks: [{ type: "text", text: "p95 = 410 ms" }] });
    return response(objective);
  });
  const markdown = await acceptanceMarkdown({ kind: "progress", goal: "audit", objective },
    value => value, new AbortController().signal);
  expect(markdown).toContain("p95 = 410 ms");
  expect(markdown).toContain("No acceptance owner");
  expect(markdown).toContain("Check release order");
});
