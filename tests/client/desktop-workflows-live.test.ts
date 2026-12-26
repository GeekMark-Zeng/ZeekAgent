import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { coreFixture } from "./helpers/desktop-core-fixture";
import { number, record, records, text } from "../../packages/client-core/records";
import { subscribe } from "../../apps/desktop/transport/sse";
import type { ServiceEvent } from "../../packages/client-sdk/protocol";

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "desktop public workflow protocol",
  () => {
    let core: Awaited<ReturnType<typeof coreFixture>>;
    beforeEach(async () => {
      core = await coreFixture();
      await core.configureModel();
    }, 30000);
    afterEach(async () => {
      await core?.dispose();
    }, 30000);

    it("streams two distinct turns and preserves snapshot and idempotent delivery identity", async () => {
      const started = await core.startSession();
      const session = record(started.session);
      const runId = text(record(started.run).run_id);
      expect((await core.settled(runId)).status).toBe("succeeded");
      const first = await core.call("listTurns", undefined, {
        session_id: text(session.id),
      });
      expect(records(first.items)).toHaveLength(1);
      const input = {
        request_id: randomUUID(),
        operation: "createTurn" as const,
        path: { session_id: text(session.id) },
        query: {},
        headers: {},
        body: {
          input: {
            content_blocks: [
              {
                type: "text",
                text: "Continue the same question and repeat the TypeScript example.",
              },
            ],
          },
          busy_action: "reject",
          development_action: "new",
        },
      };
      const accepted = await core.client.request(
        input,
        new AbortController().signal,
      );
      expect(accepted.status).toBe(202);
      expect(
        (await core.client.request(input, new AbortController().signal)).data,
      ).toEqual(accepted.data);
      const nextId = text(record(accepted.data).run_id);
      const stop = new AbortController();
      const events: ServiceEvent[] = [];
      const timeout = setTimeout(() => stop.abort(), 30000);
      try {
        await subscribe(
          core.client,
          { subscription_id: randomUUID(), run_id: nextId },
          stop.signal,
          async (event) => {
            if (event.type === "stream_event") {
              events.push(event.event);
              if (event.event.type === "run.finished") stop.abort();
            }
            return true;
          },
        );
      } finally {
        clearTimeout(timeout);
      }
      expect(events.some((event) => event.type === "attempt.started")).toBe(
        true,
      );
      const delivered = events.findIndex(
        (event) => event.type === "message.completed",
      );
      expect(delivered).toBeGreaterThan(-1);
      expect(
        events.findIndex((event) => event.type === "run.finished"),
      ).toBeGreaterThan(delivered);
      expect(
        events.find((event) => event.type === "run.finished")?.payload.status,
      ).toBe("succeeded");
      const snapshot = await core.call("getRunSnapshot", undefined, {
        run_id: nextId,
      });
      const messages = records(snapshot.messages);
      expect(
        messages.filter((message) => message.role === "user"),
      ).toHaveLength(2);
      expect(
        messages.filter(
          (message) =>
            message.role === "assistant" && message.status === "completed",
        ),
      ).toHaveLength(2);
      expect(
        JSON.stringify(
          messages.filter((message) => message.role === "assistant"),
        ),
      ).toContain("const verified = true;");
      expect(text(snapshot.snapshot_cursor)).not.toBe("");
      const title = await core.until(
        "getSessionTitleJob",
        { session_id: text(session.id) },
        (value) => ["succeeded", "failed"].includes(text(value.status)),
      );
      expect(title.status).toBe("succeeded");
      expect(record(title.result).applied).toBe(true);
      expect(
        core.model.requests.filter((value) =>
          JSON.stringify(value.messages).includes(
            "Generate a concise conversation title",
          ),
        ),
      ).toHaveLength(1);
    }, 60000);

    it("preserves workflow conversion, checkpoint edits, stepping and a human decision", async () => {
      const empty = {
        type: "object",
        properties: {},
        additionalProperties: false,
      };
      const decision = {
        type: "object",
        properties: { approved: { type: "boolean" } },
        required: ["approved"],
        additionalProperties: false,
      };
      const document = {
        schema_version: "zeek.workflow/1",
        id: "desktop-review",
        version: "1.0.0",
        input_schema: empty,
        output_schema: decision,
        state_schema: {
          type: "object",
          properties: { count: { type: "integer" } },
          required: ["count"],
          additionalProperties: false,
        },
        initial_state: { count: 0 },
        entry: "route",
        nodes: {
          route: {
            type: "branch",
            input_schema: empty,
            bindings: {},
            rules: [{ when: { "==": [1, 1] }, to: "approve" }],
            default_to: "approve",
          },
          approve: {
            type: "approval",
            input_schema: empty,
            output_schema: decision,
            bindings: {},
            prompt: "Approve this desktop protocol fixture?",
            decision_field: "approved",
            on_reject: "terminate",
          },
        },
        edges: [{ from: "approve", to: "END" }],
        output_bindings: {
          approved: { from: "/nodes/approve/output/approved" },
        },
        display: {
          name: "Desktop review",
          studio: { nodes: { route: { x: 64, y: 90 } } },
        },
      };
      expect(
        (
          await core.call("validateWorkflow", {
            source: { format: "json", document },
          })
        ).valid,
      ).toBe(true);
      const yaml = await core.call("convertWorkflow", {
        source: "graph",
        target: "yaml",
        document,
      });
      expect(
        record(
          (
            await core.call("convertWorkflow", {
              source: "yaml",
              target: "graph",
              yaml: yaml.yaml,
            })
          ).document,
        ).display,
      ).toEqual(document.display);
      const workflow = await core.call("createWorkflow", {
        name: "Desktop review",
        write_scope: { scope: "user" },
        document,
        enabled: true,
      });
      const version = await core.call(
        "createWorkflowVersion",
        { source: { format: "json", document } },
        { workflow_id: text(workflow.id) },
        number(workflow.version),
      );
      expect(text(version.compiled_graph_digest)).toMatch(/^sha256:/);
      const project = join(core.root, "project");
      await mkdir(project);
      const quote = document.nodes.approve.prompt;
      await writeFile(join(project, "workflow.json"), JSON.stringify(document));
      core.model.inspect({ path: "workflow.json", quote });
      const started = await core.startSession(
        "Prepare a workflow protocol check.",
      );
      const setup = await core.settled(text(record(started.run).run_id));
      expect(setup.status, text(setup.reason)).toBe("succeeded");
      expect(records(setup.phases).find((phase) => phase.phase === "verify")).toMatchObject({
        status: "completed",
        details: { reports: { acceptance: { report: { status: "passed" } } } },
      });
      const accepted = await core.call(
        "runWorkflow",
        {
          version_id: version.id,
          session_id: record(started.session).id,
          input: {},
          debug: true,
        },
        { workflow_id: text(workflow.id) },
      );
      const path = { run_id: text(accepted.run_id) };
      let run = await core.settled(path.run_id);
      expect(run.status).toBe("paused");
      const state = await core.call("getDebugState", undefined, path);
      expect(state.editable_fields).toContain("count");
      const points = await core.call("getBreakpoints", undefined, path);
      await core.call(
        "setBreakpoints",
        { breakpoints: [] },
        path,
        number(points.version),
      );
      await core.call(
        "updateDebugState",
        {
          expected_version: run.version,
          expected_generation: run.generation,
          checkpoint_ref: state.checkpoint_ref,
          mode: "update",
          values: { count: 2 },
        },
        path,
        number(run.version),
      );
      run = await core.settled(path.run_id);
      const changed = await core.call("getDebugState", undefined, path);
      expect(record(record(changed.values).state).count).toBe(2);
      const step = await core.call(
        "stepWorkflow",
        {
          expected_version: run.version,
          expected_generation: run.generation,
          checkpoint_ref: changed.checkpoint_ref,
        },
        path,
        number(run.version),
      );
      run = await core.until(
        "getRun",
        path,
        (value) =>
          number(value.version) > number(step.version) &&
          value.status === "paused",
      );
      const after = await core.call("getDebugState", undefined, path);
      expect(number(after.superstep)).toBeGreaterThan(
        number(changed.superstep),
      );
      await core.call(
        "resumeRun",
        {
          expected_version: run.version,
          expected_generation: run.generation,
          checkpoint_ref: run.checkpoint_ref,
          action: "continue",
        },
        path,
        number(run.version),
      );
      run = await core.until(
        "getRun",
        path,
        (value) => value.status === "waiting_input",
      );
      const question = records(
        (await core.call("listRunQuestions", undefined, path)).items,
      ).find((value) => value.status === "pending")!;
      await core.call(
        "submitRunInput",
        {
          kind: "answer",
          question_id: question.id,
          expected_generation: run.generation,
          input: {
            content_blocks: [{ type: "text", text: '{"approved":true}' }],
            attachments: [],
            mentioned_agents: [],
          },
        },
        path,
        number(run.version),
      );
      expect(
        (
          await core.until("getRun", path, (value) =>
            ["succeeded", "failed"].includes(text(value.status)),
          )
        ).status,
      ).toBe("succeeded");
    }, 60000);
  },
);
