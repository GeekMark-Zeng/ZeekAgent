import { afterEach, expect, it, vi } from "vitest";
import { acceptanceMarkdown } from "../../packages/client-core/hyperagent/acceptance-markdown";
import { synthesisLabel } from "../../packages/client-core/hyperagent/synthesis-status";

const bridge = { request: vi.fn() };

afterEach(() => vi.resetAllMocks());

const source = { kind: "delivery" as const, goal: "audit", current: true, receipt: { id: "final" } };
const reference = {
  kind: "delivery", id: "result", version: 3, digest: "sha256:original", workspace_id: "metrics",
  workspace_name: "Metrics", task_id: "measure", session_id: "session", run_id: "run", generation: 1,
};
const response = (data: unknown) => ({ data, status: 200, headers: {} });

it("includes the current work item's reported results in progress without counting them as accepted", async () => {
  const objective = { id: "audit", version: 7, requirements_revision: 3 };
  const participant = { task_id: "measure", workspace_id: "metrics", workspace_name: "Metrics" };
  const update = { ...reference, kind: "result", summary: "Six CLI tests passed; streaming output is pending.",
    created_at: "2026-12-04T01:00:00Z" };
  const row = { state: "awaiting_evidence", participants: [participant], owner_task_id: "measure" };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperObjective") return response(objective);
    if (op === "listHyperRequirements") return response({ items: [
      { ...row, text: "Build metrics" }, { ...row, text: "Exercise the CLI" },
    ] });
    if (op === "getHyperTask") return response({ ...participant, id: "measure", objective_id: "audit",
      run_id: "run", session_id: "session", execution: { generation: 1, delivery: { verification_status: "incomplete" } } });
    if (op === "listHyperTaskReports") {
      expect(options.path).toEqual({ task_id: "measure" });
      expect(options.query.objective_id).toBe("audit");
      return response(options.query.cursor ? { items: [update, { ...update, id: "older", summary: "Obsolete." }] }
        : { items: [{ ...update, run_id: "prior", summary: "Old run." },
          { ...update, workspace_id: "other", summary: "Other workspace." }], next_cursor: "next" });
    }
    throw Error("Unexpected request " + op);
  });
  const md = await acceptanceMarkdown(bridge.request, { kind: "progress", goal: "audit", objective }, k => k, new AbortController().signal);
  expect(md).toContain("0 of 2 requirements have current evidence");
  expect(md).toContain("Workspace-reported results pending acceptance");
  expect(md).toContain("Verification incomplete");
  expect(md.split(update.summary)).toHaveLength(2);
  expect(md).not.toMatch(/Obsolete|Old run|Other workspace/);
  expect(bridge.request.mock.calls.filter(([op]) => op === "getHyperTask")).toHaveLength(1);
});

it.each(["progress", "delivery"] as const)(
  "attributes a separate check to both verified workspaces in the %s report without redundant task or message reads",
  async kind => {
    const objective = { id: "audit", version: 4, requirements_revision: 2 };
    const receipt = (workspace: string, n: number) => ({
      workspace_name: workspace, workspace_id: "w" + n, task_id: "t" + n, session_id: "s" + n,
      run_id: "r" + n, generation: 1, message_id: "m" + n, message_version: 2, message_digest: "d" + n,
      snapshot_digest: "snapshot" + n, process_ids: ["p" + n], check: "acceptance",
    });
    const a = receipt("Ledger", 1), b = receipt("Roster", 2);
    const row = (proof: typeof a, name: string) => kind === "progress"
      ? { text: name, state: "local_verified", owner_task_id: proof.task_id, participants: [a, b], evidence: proof }
      : { requirement: name, state: "local_verified", reply: { ...proof, kind: "delivery", id: proof.message_id,
        version: proof.message_version, digest: proof.message_digest } };
    const rows = [row(a, "Build ledger"), row(b, "Build roster"), {
      ...row(a, "Check each workspace"), separate_acceptance: true, peer_evidence: [b],
    }];
    const messages: string[] = [];
    bridge.request.mockImplementation(async (op, options) => {
      if (op === "getHyperObjective") return response(objective);
      if (op === "listHyperRequirements" || op === "listHyperDeliveryOutcomes") return response({ items: rows });
      expect(op).toBe("getMessage");
      const id = options.path.message_id;
      const proof = id === a.message_id ? a : b;
      messages.push(id);
      return response({ id, session_id: proof.session_id, version: 2, role: "assistant", status: "completed",
        content_digest: proof.message_digest, content_blocks: [{ type: "text", text: "Answer from " + proof.workspace_name }] });
    });
    const report = await acceptanceMarkdown(bridge.request, kind === "delivery" ? source : { kind, goal: "audit", objective },
      key => key, new AbortController().signal);
    expect(report.split("\n").find(line => line.startsWith("| Check each workspace |"))).toMatch(/Ledger.*Roster/);
    expect(report).toContain("Ledger · Requirement 1, 3");
    expect(report).toContain("Roster · Requirement 2, 3");
    expect(messages.sort()).toEqual(["m1", "m2"]);
  },
);

it("explains why a coordinator decision failed its independent review", () => {
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_execution_scope" }))
    .toBe("The execution record does not support the claimed action or permission");
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_missing_requirement" }))
    .toBe("The decision omits a requested deliverable");
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_claim_bindings_incomplete" }))
    .toBe("Some decision statements are missing matching citation numbers");
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_unsupported_citation" }))
    .toBe("A cited passage does not support the claim");
  expect(synthesisLabel({ status: "blocked", reason: "synthesis_citation_mismatch" }))
    .toBe("The decision could not be verified against its citations");
});

it("never quotes a reply from another session or reads a peer outside the assigned workspaces", async () => {
  const objective = { id: "audit", version: 1, requirements_revision: 2 };
  const proof = { task_id: "task", workspace_id: "local", workspace_name: "Local", run_id: "run",
    generation: 1, session_id: "local-s", message_id: "local-m", message_version: 2, message_digest: "digest" };
  const peer = { ...proof, task_id: "peer", workspace_id: "foreign", session_id: "foreign-s", message_id: "foreign-m" };
  const reads: string[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperRequirements") return response({ items: [{
      id: "check", state: "local_verified", text: "Check each", separate_acceptance: true, owner_task_id: proof.task_id,
      evidence: proof, peer_evidence: [peer], participants: [proof, { task_id: "peer", workspace_id: "assigned" }],
    }] });
    if (op === "getHyperObjective") return response(objective);
    expect(op).toBe("getMessage");
    reads.push(options.path.message_id);
    return response({ id: "local-m", session_id: "foreign-s", version: 2, role: "assistant", status: "completed",
      content_digest: "digest", content_blocks: [{ type: "text", text: "Unrelated answer" }] });
  });
  const md = await acceptanceMarkdown(bridge.request, { kind: "progress", goal: "audit", objective }, k => k, new AbortController().signal);
  expect(md).toContain("Source unavailable");
  expect(md).not.toContain("Unrelated answer");
  expect(reads).toEqual(["local-m"]);
});

it("exports the coordinator's accepted decision and its versioned evidence", async () => {
  const proof = { status: "verified", summary: "Hold the release.", next_steps: ["Reconcile the ledger."],
    citations: ["Short by 750 cents.", "Entries are missing."].map(quote =>
      ({ quote, source: { ...reference, kind: "result" } })) };
  bridge.request.mockResolvedValue(response({ items: [{ id: "decision", requirement: "Recommend go or hold",
    state: "coordinator_verified", synthesis: proof }] }));
  const markdown = await acceptanceMarkdown(bridge.request, source, value => value, new AbortController().signal);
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
  const markdown = await acceptanceMarkdown(bridge.request, source, key => key, new AbortController().signal);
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
  const markdown = await acceptanceMarkdown(bridge.request, source, value => value, new AbortController().signal);
  expect(markdown.split(answer)).toHaveLength(2);
  expect(markdown).toContain("> | p95 | **410 ms** |");
  expect(markdown).not.toContain("![Do not load](https:");
  expect(markdown).toContain(summary);
  expect(markdown).not.toContain("PRIVATE");
  expect(bridge.request.mock.calls.filter(([op]) => op === "getMessage")).toHaveLength(1);
});

it("exports verified source lines once and keeps the original reply reference", async () => {
  const cited = "Amounts use integers.\nrelease.txt:5  return  cents;";
  bridge.request.mockImplementation(async (op) => op === "listHyperDeliveryOutcomes"
    ? response({ items: [{ requirement: "Inspect the release", state: "local_verified", reply: reference,
      verification_summary: cited, source_citations_verified: true }] })
    : response({ ...reference, role: "assistant", status: "completed", session_id: reference.session_id,
      content_digest: reference.digest, content_blocks: [{ type: "text", text: "Incorrect line release.txt:2" }] }));
  const markdown = await acceptanceMarkdown(bridge.request, source, key => key, new AbortController().signal);
  expect(markdown.split(cited)).toHaveLength(2);
  expect(markdown).not.toContain("release.txt:2");
  expect(markdown).toContain("Original reply");
  expect(bridge.request.mock.calls.map(([op]) => op)).toEqual(["listHyperDeliveryOutcomes"]);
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
  const markdown = await acceptanceMarkdown(bridge.request, source, value => value, new AbortController().signal);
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
  const markdown = await acceptanceMarkdown(bridge.request, { kind: "progress", goal: "audit", objective },
    value => value, new AbortController().signal);
  expect(markdown).toContain("p95 = 410 ms");
  expect(markdown).toContain("No acceptance owner");
  expect(markdown).toContain("Check release order");
});
