import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir, readFile, stat, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { barrier, decisions, names, observations, reviewing, scope, system, tool } from "../coordination/scenario.mjs";
import { localModel, reply } from "./fixture.mjs";
import {
  answer,
  begin,
  chat,
  configure,
  final,
  model,
  project,
  result,
  schema,
  settled,
  wait,
  workspace,
} from "./service.mjs";

const instruction = "Read guide.md and verify it contains the requested result.";
const observed = "Verified result.";
const proposal = { text: "Workflow result" };
const textObject = (key) => ({ type: "object", properties: { [key]: { type: "string" } }, required: [key] });

function document() {
  return {
    schema_version: "zeek.workflow/1",
    id: "docs",
    version: "1",
    state_schema: { type: "object", additionalProperties: false },
    input_schema: textObject("topic"),
    output_schema: textObject("text"),
    entry: "generate",
    nodes: {
      generate: {
        type: "agent",
        agent_ref: "builtin:zeekagent",
        model_ref: "controlled/fixture",
        input_schema: textObject("topic"),
        output_schema: textObject("text"),
        permission: "workspace_full",
        tools: ["read_file", "write_file"],
        bindings: { topic: { from: "/input/topic" } },
        prompt: "Create guide.md and return the requested JSON.",
        write_scope: { allow: [{ kind: "file", path: "guide.md", operations: ["create", "write"] }], deny: [] },
      },
    },
    edges: [{ from: "generate", to: "END" }],
    output_bindings: { text: { from: "/nodes/generate/output/text" } },
  };
}

async function checkedProject(t, { quote = observed, edit = false, pause } = {}) {
  const { restart, folder } = await project(t);
  const guide = join(folder, "guide.md");
  const checks = [];
  const peer = await chat(t, async (input) => {
    const decision = scope(input);
    if (decision) return decision;
    const gotReceipt = input.messages.some((entry) => entry.role === "tool");
    if (reviewing(input)) {
      checks.push(input);
      if (!gotReceipt) return tool("read_file", { path: "guide.md" });
      if (pause) await pause();
      if (edit) await writeFile(guide, "Changed independently.");
      return tool("submit_verification", {
        observations: decisions(input).map(({ criterion_id }) => ({
          criterion_id,
          finding: observed,
          citations: [{ path: "guide.md", quote }],
        })),
      });
    }
    if (!system(input).includes("Run only the declared workflow step")) return answer("Ready.");
    if (!gotReceipt) return tool("write_file", { path: "guide.md", content: observed });
    return answer(proposal);
  });
  return { restart, folder, guide, peer, checks };
}

async function startWorkflow(client, { folder, peer }, spec, enabled, topic = "Create guide.md") {
  await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
  const task = await begin(client, "Hello", {
    workspace_id: await workspace(client, folder),
    permission_level: "workspace_full",
  });
  assert.equal((await result(client, task)).status, "succeeded");
  const check = { name: "review", stage: "review", instructions: instruction, required: true };
  await client.patch("/service/settings", {
    pipeline: { intent: "off", verification: { enabled, checks: [check] } },
  });
  const workflow = schema(
    "Workflow",
    await client.post(
      "/workflows",
      {
        name: "Docs",
        enabled: true,
        write_scope: { scope: "user" },
        document: spec,
      },
      randomUUID(),
      201,
    ),
  );
  const run = schema(
    "RunAccepted",
    await client.post("/workflows/" + workflow.id + "/runs", {
      version_id: workflow.current_version_id,
      session_id: task.session.id,
      input: { topic },
      debug: false,
    }),
  );
  return "/runs/" + run.run_id;
}

async function runWorkflow(t, { enabled = true, ...options } = {}) {
  const setup = await checkedProject(t, options);
  const { restart, guide, peer, checks } = setup;
  return restart(async (client) => {
    const path = await startWorkflow(client, setup, document(), enabled);
    const done = schema("Run", await wait(client, path, final, 18_000));
    peer.check();
    const actors = (await client.get(path + "/invocations")).items.map((item) => schema("Invocation", item));
    return { run: done, actors, checks, file: await readFile(guide, "utf8") };
  });
}

test("a workflow node releases structured output only after checking its exact write", async (t) => {
  const { run, actors, checks, file } = await runWorkflow(t);
  assert.equal(file, observed);
  assert.equal(run.status, "succeeded");
  assert.equal(checks.length, 2);
  assert.ok(JSON.stringify(checks[0].messages).includes(instruction));
  assert.ok(JSON.stringify(checks[1].messages).includes(observed));
  for (const check of checks) {
    assert.deepEqual(names(check), new Set(["read_file", "submit_verification", "report_missing_evidence"]));
  }
  const reviewer = actors.find((a) => a.task_id);
  assert.equal(reviewer.kind, "command_check");
  assert.equal(reviewer.status, "succeeded");
  const owner = actors.find((a) => a.id === reviewer.parent_id);
  assert.ok(owner.phases.some((phase) => phase.phase === "verify" && phase.status === "completed"));
  assert.deepEqual(owner.structured_result.output, proposal);
  const evidence = owner.structured_result.verification;
  assert.equal(evidence.status, "passed");
  assert.ok(evidence.receipts.length && Object.hasOwn(evidence.checks, "review"));
  assert.equal(evidence.version, reviewer.structured_result.assessment.version);
});

test("a fabricated citation after an actual read cannot release proposed workflow output", async (t) => {
  const { run, actors, checks } = await runWorkflow(t, { quote: "Unobserved text." });
  assert.equal(checks.length, 2);
  assert.equal(run.status, "waiting_input");
  assert.ok(!JSON.stringify(actors).includes(proposal.text));
});

test("a concurrent document change invalidates the previous workflow review read", async (t) => {
  const { run, actors, checks, file } = await runWorkflow(t, { edit: true });
  assert.equal(checks.length, 2);
  assert.ok(JSON.stringify(checks[1].messages).includes(observed));
  assert.equal(file, "Changed independently.");
  assert.equal(run.status, "recovery_required");
  assert.ok(!JSON.stringify(actors).includes(proposal.text));
});

test("a disabled workflow check does not cause an extra model call", async (t) => {
  const { run, file, checks } = await runWorkflow(t, { enabled: false });
  assert.equal(file, observed);
  assert.equal(run.status, "succeeded");
  assert.equal(checks.length, 0);
});

async function writtenFile(client, path, file) {
  const actions = (await client.get(path + "/operations")).items.filter(
    (op) => op.normalized_action.tool === "write_file",
  );
  assert.equal(actions.length, 1);
  const { ino, mtimeNs } = await stat(file, { bigint: true });
  assert.equal(await readFile(file, "utf8"), observed);
  return { id: actions[0].id, ino, mtimeNs };
}

test("a restarted workflow accepts its pending approval without repeating the checked write", async (t) => {
  const setup = await checkedProject(t);
  const { guide, peer, restart, checks } = setup;
  const spec = document();
  spec.nodes.approve = {
    type: "approval",
    input_schema: textObject("text"),
    output_schema: { type: "object", required: ["approved"], properties: { approved: { type: "boolean" } } },
    bindings: { text: { from: "/nodes/generate/output/text" } },
    decision_field: "approved",
    prompt: "Publish the verified guide?",
    on_reject: "terminate",
  };
  spec.edges = [
    { from: "generate", to: "approve" },
    { from: "approve", to: "END" },
  ];
  const { path, receipt, question, sent } = await restart(async (client) => {
    const path = await startWorkflow(client, setup, spec, true);
    const pending = await wait(client, path, final, 18_000);
    assert.equal(pending.status, "waiting_input");
    const page = schema("RunQuestionPage", await client.get(path + "/questions"));
    assert.equal(page.items.length, 1);
    const [question] = page.items;
    assert.equal(question.status, "pending");
    assert.equal(question.prompt, spec.nodes.approve.prompt);
    assert.equal(checks.length, 2);
    return { path, receipt: await writtenFile(client, path, guide), question, sent: peer.calls.length };
  });
  await restart(async (client) => {
    const current = await client.get(path);
    assert.equal(current.status, "waiting_input");
    assert.deepEqual((await client.get(path + "/questions")).items, [question]);
    const id = randomUUID();
    const answer = () =>
      client.post(
        path + "/inputs",
        {
          kind: "answer",
          question_id: question.id,
          expected_generation: current.generation,
          input: { content_blocks: [{ type: "text", text: JSON.stringify({ approved: true }) }] },
        },
        id,
        202,
        { etag: '"' + current.version + '"' },
      );
    const confirmed = await answer();
    const done = await wait(client, path, (r) => final(r) && r.status !== "waiting_input");
    assert.equal(done.status, "succeeded");
    assert.deepEqual(await answer(), confirmed);
    assert.deepEqual(await writtenFile(client, path, guide), receipt);
    const actors = (await client.get(path + "/invocations")).items;
    assert.equal(actors.filter((a) => a.kind === "command_check").length, 1);
    assert.equal(checks.length, 2);
    assert.equal(peer.calls.length, sent);
  });
});

test("a cancellation during verification cannot publish or automatically rerun the node on restart", async (t) => {
  const gate = barrier();
  const setup = await checkedProject(t, { pause: gate.pause });
  const { guide, peer, restart, checks } = setup;
  const { path, receipt, sent } = await restart(async (client) => {
    const path = await startWorkflow(client, setup, document(), true);
    try {
      await gate.start();
      const current = await client.get(path);
      await client.post(
        path + "/cancel",
        {
          expected_version: current.version,
          expected_generation: current.generation,
          reason: "Cancel during the review.",
        },
        randomUUID(),
        202,
        { etag: '"' + current.version + '"' },
      );
      assert.equal((await wait(client, path, final)).status, "recovery_required");
    } finally {
      gate.release();
    }
    assert.ok(!JSON.stringify(await client.get(path + "/invocations")).includes(proposal.text));
    return { path, receipt: await writtenFile(client, path, guide), sent: peer.calls.length };
  });
  await restart(async (client) => {
    const current = await client.get(path);
    assert.equal(current.status, "recovery_required");
    await client.post(
      path + "/resume",
      {
        action: "continue",
        checkpoint_ref: current.checkpoint_ref,
        expected_generation: current.generation,
        expected_version: current.version,
      },
      randomUUID(),
      409,
      { etag: '"' + current.version + '"' },
    );
    assert.equal((await client.get(path)).status, "recovery_required");
    assert.ok(!JSON.stringify(await client.get(path + "/invocations")).includes(proposal.text));
    assert.deepEqual(await writtenFile(client, path, guide), receipt);
    assert.equal(checks.length, 2);
    assert.equal(peer.calls.length, sent);
  });
});

test("a sibling workflow step cannot discover, fetch or inherit its predecessor's accepted task", async (t) => {
  const { folder, restart } = await project(t);
  const coordination = ["start_agent_task", "get_agent_tasks", "wait_agent_tasks", "reply_agent_task"];
  const child = {
    title: "Inspect the supplied topic",
    purpose: "analysis",
    task: "Check the assigned excerpt.",
    acceptance_criteria: ["Return a supported result."],
    read_paths: [{ kind: "file", path: "guide.md" }],
  };
  const spec = document();
  const node = spec.nodes.generate;
  delete node.write_scope;
  node.tools = ["read_file", ...coordination];
  node.prompt = "Delegate a read-only inspection.";
  spec.nodes.sibling = { ...node, prompt: "Check sibling isolation." };
  spec.edges = [
    { from: "generate", to: "sibling" },
    { from: "sibling", to: "END" },
  ];
  spec.output_bindings.text.from = "/nodes/sibling/output/text";
  const privateResult = "The private check found a violet bookmark.";
  await writeFile(join(folder, "guide.md"), "A violet bookmark.");
  let accepted;
  let receipts;
  const peer = await chat(t, (input) => {
    const decision = scope(input);
    if (decision) return decision;
    const history = observations(input);
    const last = history.at(-1);
    if (system(input).includes("Complete only this child assignment")) {
      if (!last) return tool("read_file", { path: "guide.md" });
      assert.match(JSON.stringify(last), /violet bookmark/);
      return answer(privateResult);
    }
    if (!system(input).includes("Run only the declared workflow step")) return answer("Ready.");
    if (JSON.stringify(input.messages).includes(spec.nodes.sibling.prompt)) {
      assert.ok(accepted);
      assert.ok(!JSON.stringify(input.messages).includes(privateResult));
      if (!last) {
        assert.ok(!JSON.stringify(input.messages).includes(accepted));
        return tool("get_agent_tasks", { include_completed: true });
      }
      if (history.length === 1) return tool("get_agent_tasks", { task_ids: [accepted] });
      if (history.length === 2) return tool("start_agent_task", { ...child, depends_on: [accepted] });
      receipts = history;
      return answer({ text: "Isolated." });
    }
    if (!last) return tool("start_agent_task", child);
    assert.ok(!last.error && history.length <= 10);
    if (last.status === "accepted") {
      accepted = history[0].id;
      return answer({ text: "Checked." });
    }
    const complete = last.items?.find((item) => item.status === "succeeded");
    if (!complete) return tool("wait_agent_tasks", { timeout_seconds: 4, after_cursor: last.cursor ?? 0 });
    if (!complete.contract) return tool("get_agent_tasks", { task_ids: [complete.id] });
    assert.equal(complete.id, history[0].id);
    return tool("reply_agent_task", { task_id: complete.id, expected_revision: complete.revision, action: "accept" });
  });
  await restart(async (client) => {
    const path = await startWorkflow(client, { folder, peer }, spec, false, "Inspect guide.md");
    const run = schema("Run", await wait(client, path, final, 24_000));
    peer.check();
    assert.equal(run.status, "succeeded");
    assert.equal(receipts.length, 3);
    const [listed, requested, inherited] = receipts;
    assert.deepEqual(listed.items, []);
    assert.deepEqual(requested.items, []);
    assert.ok(inherited.error);
    const tasks = (await client.get("/developments/" + run.development_id + "/agent-tasks")).items;
    assert.deepEqual(
      tasks.map(({ id, status }) => [id, status]),
      [[accepted, "accepted"]],
    );
    const actors = (await client.get(path + "/invocations")).items.filter((a) => a.kind === "subagent");
    assert.deepEqual(
      actors.map((a) => a.summary),
      [privateResult],
    );
  });
});

async function importPlugin(client, source) {
  const plan = schema(
    "InstallationPlan",
    await client.post(
      "/plugins/import-plans",
      {
        source_ref: { kind: "local", path: source },
        write_scope: { scope: "user" },
        conflict_policy: "reject",
      },
      randomUUID(),
      201,
    ),
  );
  const operation = await client.post(
    "/installation-plans/" + plan.id + "/execute",
    { plan_digest: plan.digest, expected_version: plan.version },
    randomUUID(),
    202,
    { etag: '"' + plan.version + '"' },
  );
  const job = await settled(client, operation);
  assert.equal(job.status, "succeeded");
  return schema("Plugin", await client.get("/plugins/" + job.result.installed_resource_id));
}

test("a plugin exposes only its exact compiled workflow, preserving the component switch on restart", async (t) => {
  const { root, restart } = await project(t);
  const source = join(root, "package");
  await mkdir(source);
  await writeFile(
    join(source, "plugin.json"),
    JSON.stringify({
      name: "workflow-plugin",
      version: "1.0.0",
      components: { workflows: ["workflow.json"] },
    }),
  );
  await writeFile(join(source, "workflow.json"), JSON.stringify(document()));
  const peer = await chat(t, () => assert.fail("Plugin import must not run the workflow"));
  const { workflow, plugin, version } = await restart(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const plugin = await importPlugin(client, source);
    const workflows = schema("WorkflowPage", await client.get("/workflows")).items;
    assert.equal(workflows.length, 1);
    const workflow = workflows[0];
    assert.equal(workflow.source.scope, "plugin");
    assert.equal(workflow.enabled, false);
    assert.equal(workflow.template_document.id, document().id);
    const path = "/workflows/" + workflow.id;
    const publish = (doc, status) =>
      client.post(
        path + "/versions",
        {
          source: { format: "json", document: doc },
        },
        randomUUID(),
        status,
        { etag: '"' + workflow.version + '"' },
      );
    const changed = structuredClone(workflow.template_document);
    changed.nodes.generate.prompt = "Different request";
    await publish(changed, 403);
    const version = schema("WorkflowVersion", await publish(workflow.template_document, 201));
    const compiled = await client.get(path);
    assert.equal(compiled.enabled, false);
    assert.equal(compiled.current_version_id, version.id);
    assert.equal((await client.patch(path, { enabled: true })).enabled, true);
    await client.patch("/plugins/" + plugin.id, { enabled: false });
    assert.equal((await client.get(path)).enabled, false);
    return { workflow, plugin, version };
  });
  await restart(async (client) => {
    const path = "/workflows/" + workflow.id;
    assert.equal((await client.get(path)).enabled, false);
    await client.patch("/plugins/" + plugin.id, { enabled: true });
    const reopened = await client.get(path);
    assert.equal(reopened.enabled, true);
    assert.equal(reopened.current_version_id, version.id);
  });
  assert.equal(peer.calls.length, 0);
});

// A separate in-process peer implements only the messages needed by this
// fixture. The component below is registered against its own ephemeral port.
async function toolPeer(t, response) {
  const invocations = [];
  const server = await localModel(t, ({ path, method, body }) => {
    assert.equal(method, "POST");
    assert.equal(path, "/v1");
    const message = { jsonrpc: "2.0", id: body.id };
    switch (body.method) {
      case "server/discover":
        return { ...message, error: { code: -32601, message: "Method not found" } };
      case "initialize":
        return {
          ...message,
          result: {
            capabilities: { tools: {} },
            protocolVersion: "2025-06-18",
            serverInfo: { name: "offline", version: "1" },
          },
        };
      case "notifications/initialized":
        return reply(202, "");
      case "tools/list":
        return {
          ...message,
          result: {
            tools: [
              {
                name: "ping",
                description: "Confirm a label",
                inputSchema: textObject("record"),
                outputSchema: textObject("text"),
              },
            ],
          },
        };
      case "tools/call":
        invocations.push(body.params);
        return { ...message, result: { content: [{ type: "text", text: "Display text only." }], ...response } };
      default:
        assert.fail("Unexpected message: " + body.method);
    }
  });
  return { ...server, invocations };
}

async function decideOnce(client, tickets, decision) {
  assert.equal(tickets.length, 1);
  const path = "/approvals/" + tickets[0];
  const ticket = await client.get(path);
  assert.deepEqual(ticket.allowed_grant_scopes, ["none"]);
  await client.post(
    path + "/decisions",
    {
      decision,
      grant_scope: "none",
      expected_version: ticket.request_version,
      action_digest: ticket.action_digest,
    },
    randomUUID(),
    200,
    { etag: '"' + ticket.version + '"' },
  );
}

async function connectTool(client, session_id, url) {
  const server = await client.post(
    "/mcp-servers",
    {
      name: "offline",
      enabled: true,
      write_scope: { scope: "user" },
      connection: { transport: "streamable_http", url, auth: { type: "none" } },
    },
    randomUUID(),
    201,
  );
  const path = "/mcp-servers/" + server.id;
  const start = await client.post(
    path + "/connections",
    { session_id, execution_context: { mode: "trusted_local" } },
    randomUUID(),
    201,
  );
  const job = await settled(client, start);
  assert.equal(job.status, "waiting_approval");
  await decideOnce(client, job.approval_ids, "approve");
  const done = await wait(client, "/jobs/" + start.job_id, (item) => item.status !== "waiting_approval" && final(item));
  assert.equal(done.status, "succeeded");
  const tools = (await client.get(path + "/tools")).items;
  assert.equal(tools.length, 1);
  const [tool] = tools;
  if (!tool.enabled) {
    await client.get("/mcp-tools/" + tool.id, {
      method: "PATCH",
      etag: '"' + tool.version + '"',
      body: { enabled: true, catalog_digest: tool.catalog_digest },
    });
  }
  return server.id;
}

async function toolFlow(t, response, decision = "approve") {
  const { folder, restart } = await project(t);
  const peer = await chat(t, () => answer("Ready."));
  const stub = await toolPeer(t, response);
  return restart(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Hello", {
      workspace_id: await workspace(client, folder),
      harness_mode: "standard",
      permission_level: "workspace_full",
    });
    assert.equal((await result(client, task)).status, "succeeded");
    const session = task.session.id;
    const server = await connectTool(client, session, stub.endpoint);
    const spec = document();
    spec.nodes.generate = {
      type: "mcp_tool",
      server_ref: server,
      tool_name: "ping",
      input_schema: textObject("record"),
      output_schema: textObject("text"),
      bindings: { record: { from: "/input/topic" } },
    };
    const workflow = await client.post(
      "/workflows",
      {
        name: "Direct check",
        enabled: true,
        write_scope: { scope: "user" },
        document: spec,
      },
      randomUUID(),
      201,
    );
    const before = peer.exchanges.length;
    const execution = await client.post("/workflows/" + workflow.id + "/runs", {
      version_id: workflow.current_version_id,
      session_id: session,
      input: { topic: "sample" },
    });
    const path = "/runs/" + execution.run_id;
    const pending = await wait(client, path, final);
    assert.equal(pending.status, "waiting_approval");
    assert.equal(stub.invocations.length, 0);
    await decideOnce(client, pending.pending_approval_ids, decision);
    const run = await wait(client, path, (item) => item.status !== "waiting_approval" && final(item));
    assert.equal(peer.exchanges.length, before);
    const actors = (await client.get(path + "/invocations")).items;
    assert.ok(!JSON.stringify(actors).includes("Display text only."));
    assert.equal(stub.invocations.length, decision === "approve" ? 1 : 0);
    if (decision === "approve") assert.deepEqual(stub.invocations[0].arguments, { record: "sample" });
    return { run, actors };
  });
}

for (const field of ["structuredContent", "structured_content"]) {
  test("an explicit tool node publishes only the " + field + " record", async (t) => {
    const record = { text: "Admitted." };
    const { run, actors } = await toolFlow(t, { [field]: record });
    assert.equal(run.status, "succeeded");
    assert.equal(actors.length, 2);
    for (const actor of actors) {
      assert.equal(actor.kind, "workflow");
      assert.equal(actor.status, "succeeded");
      assert.deepEqual(actor.structured_result.output, record);
    }
  });
}

test("declining a proposed tool node leaves the workflow waiting without sending a tool request", async (t) => {
  const { run, actors } = await toolFlow(t, { structuredContent: { text: "Unused." } }, "reject");
  assert.equal(run.status, "waiting_input");
  assert.ok(!JSON.stringify(actors).includes("Unused."));
});

test("an error result cannot publish even when it contains valid structured content", async (t) => {
  const { run, actors } = await toolFlow(t, { isError: true, structuredContent: { text: "Withheld." } });
  assert.equal(run.status, "waiting_input");
  assert.ok(!JSON.stringify(actors).includes("Withheld."));
});

test("a missing structured payload requires reconciliation instead of using display text", async (t) => {
  const { run } = await toolFlow(t, {});
  assert.equal(run.status, "recovery_required");
});
