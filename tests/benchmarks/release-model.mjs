// These responses exist only on loopback. All captures, reads and acceptance
// receipts must be produced by the running service and real paired browser.
import assert from "node:assert/strict";
import { basename, dirname, join } from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { setTimeout as sleep } from "node:timers/promises";
import { createServer } from "node:http";
import { once } from "node:events";

const page =
  '<!doctype html><html lang="en"><title>Release check</title>\n' +
  '<button id="check">Check release</button><output></output>\n' +
  "<script>document.querySelector('button').onclick = () => setTimeout(() => {\n" +
  "  document.querySelector('output').textContent = 'Release ready';\n}, 800);</script></html>";

export const keepScope = { action: "keep", evidence: "", write_scope: null, release_ids: [], question: "" };
export const call = (name, args) => ({ name, args });

export function exactlyOne(values, label) {
  assert.equal(values.length, 1, "Expected one " + label);
  return values[0];
}

export function receipt(messages) {
  const result = messages.findLast((entry) => entry.role === "tool")?.content;
  const body = Array.isArray(result) ? result.find((b) => b.type === "text")?.text : result;
  assert.equal(typeof body, "string", "Missing execution receipt");
  try {
    return JSON.parse(body);
  } catch {
    // The runtime may follow a JSON result with a separate context note.
    for (const [line, chunk] of body.split("\n").entries()) {
      if (chunk.endsWith("}")) {
        const first = body.split("\n", line + 1).join("\n");
        try {
          return JSON.parse(first);
        } catch {
          /* continue to a complete object */
        }
      }
    }
    throw new Error("Malformed tool receipt");
  }
}

export class Board {
  constructor(root, count = 10, label = "") {
    this.label = label;
    const name = label ? label + " release" : "release";
    this.paths = Array.from({ length: count }, (_, i) =>
      join(root, (label || "Board") + "-" + String(i).padStart(2, "0"), "project"),
    );
    this.plans = this.paths.map((path, i) => ({
      outcome: "Inspect " + name + " batch " + String(i).padStart(2, "0"),
      workspace_reference: path,
    }));
    this.quotes = this.paths.map(
      (path, i) => (i ? "Inspect the " + name + " note" : "Check the " + name + " page") + ' in "' + path + '".',
    );
    this.rateLimits = 0;
    this.inflight = 0;
    this.reset();
  }

  reset(throttle = false) {
    assert.equal(this.inflight, 0);
    this.steps = this.paths.map(() => 0);
    this.peak = 0;
    this.limited = throttle;
    this.browserProcess = null;
  }

  async register(client) {
    for (const [i, path] of this.paths.entries()) {
      await mkdir(path, { recursive: true });
      const name = basename(dirname(path));
      await client.post("/workspaces", { root_path: path, name }, Buffer.from(name).toString("hex"), 201);
      if (!i) await writeFile(join(path, "index.html"), page);
      else await writeFile(join(path, "release.txt"), "Release " + String(i).padStart(2, "0") + " accepted.");
    }
  }

  plan() {
    return JSON.stringify({
      summary: "Assign local release checks",
      proposals: this.plans,
      dependencies: [],
      source_assignments: this.quotes.map((quote, i) => ({
        input_revision: 1,
        quote,
        owner_index: i,
        participant_indices: [i],
      })),
    });
  }

  report(i) {
    const action = i ? "release note read." : "release page verified.";
    return this.label + " release " + String(i).padStart(2, "0") + ": " + action;
  }

  async act(i, messages, screenshot) {
    if (i === 1 && this.limited) {
      this.limited = false;
      this.rateLimits++;
      return { retryAfter: 1 };
    }
    const step = ++this.steps[i];
    const requirement = this.quotes[i];
    if (step === 1) {
      this.peak = Math.max(this.peak, ++this.inflight);
      try {
        if (!screenshot) await sleep(250);
      } finally {
        this.inflight--;
      }
      if (i) return call("read_file", { path: "release.txt" });
      const calls = [
        { tool: "browser_click", arguments: { target: "#check" } },
        { tool: "browser_verify_text_visible", arguments: { text: "Release ready" }, requirement },
      ];
      if (screenshot) {
        calls.push({ tool: "browser_take_screenshot", arguments: { type: "png", filename: "release.png" } });
      }
      return call("run_browser", { entry_path: "index.html", input_paths: ["index.html"], calls });
    }
    if (step === 2) {
      const observed = receipt(messages);
      if (!i) {
        assert.equal(observed.exit_code, 0, "The browser did not return a successful receipt");
        assert.ok(observed.process_id, "Missing browser process");
        this.browserProcess = observed.process_id;
      } else {
        assert.equal(observed.text.trim(), "Release " + String(i).padStart(2, "0") + " accepted.");
      }
      const refs = {
        dependency_paths: [i ? "release.txt" : "index.html"],
        process_ids: i ? [] : [this.browserProcess],
      };
      return call("submit_verification", {
        status: "passed",
        summary: "Observed check result.",
        findings: [],
        affected_paths: [],
        ...refs,
        acceptance_items: [
          {
            requirement,
            status: "passed",
            ...refs,
            ...(i
              ? {
                  evidence_kind: "inspection",
                  evidence: "Inspected the changed content and the supporting source.",
                }
              : { evidence: "Observed through the declared native entry point." }),
          },
        ],
      });
    }
    assert.equal(step, 3, "Unexpected retry");
    return "Hello";
  }
}

export class ReleaseModel {
  constructor(boards, { screenshot = false } = {}) {
    this.boards = boards;
    this.screenshot = screenshot;
    this.barrier = boards.length === 2 ? Promise.withResolvers() : null;
    this.waiting = this.peak = this.count = 0;
    this.reported = new Set();
  }

  async respond({ messages, tools = [] }) {
    const prompt = JSON.stringify(messages);
    const available = new Set(tools.map((t) => t.function.name));
    if (prompt.includes("Propose the outcomes")) {
      const matches = this.boards.filter(
        (board) => !board.label || prompt.includes("Check the " + board.label + " release page"),
      );
      return exactlyOne(matches, "planning board").plan();
    }
    if (available.has("resolve_task_scope")) return call("resolve_task_scope", keepScope);

    const matches = this.boards.flatMap((board) =>
      board.plans.flatMap((plan, index) => (prompt.includes(plan.outcome) ? [{ board, index }] : [])),
    );
    const { board, index } = exactlyOne(matches, "assigned outcome");
    if (this.barrier) {
      if (!board.steps[index]) {
        this.peak = Math.max(this.peak, ++this.waiting);
        try {
          await this.barrier.promise;
          return await board.act(index, messages, false);
        } finally {
          this.waiting--;
        }
      }
      const summary = board.report(index);
      if (board.steps[index] === 2 && !this.reported.has(summary)) {
        assert.ok(available.has("report_to_coordinator"));
        this.reported.add(summary);
        return call("report_to_coordinator", { kind: "result", summary });
      }
    }
    return board.act(index, messages, this.screenshot);
  }
}

function reply(data, step) {
  const base = { created: 1, model: "test-model", id: "replay-" + step, object: "chat.completion.chunk" };
  const tool = typeof data !== "string";
  const delta = tool
    ? {
        tool_calls: [
          {
            index: 0,
            id: "replay-" + step + "-0",
            type: "function",
            function: { name: data.name, arguments: JSON.stringify(data.args) },
          },
        ],
      }
    : { content: data };
  const output = [
    { choices: [{ index: 0, delta: { role: "assistant", ...delta }, finish_reason: null }] },
    { choices: [{ index: 0, delta: {}, finish_reason: tool ? "tool_calls" : "stop" }] },
  ];
  if (data === "Hello")
    output.push({ choices: [], usage: { prompt_tokens: 4, completion_tokens: 1, total_tokens: 5 } });
  return (
    output.map((chunk) => "data: " + JSON.stringify({ ...base, ...chunk }) + "\n\n").join("") + "data: [DONE]\n\n"
  );
}

export async function withLoopback(model, run) {
  let problem;
  const server = createServer(async (req, res) => {
    try {
      assert.equal(req.method, "POST");
      assert.equal(req.url, "/v1/chat/completions");
      const chunks = [];
      let size = 0;
      for await (const chunk of req) {
        assert.ok((size += chunk.length) <= 8 * 1024 * 1024);
        chunks.push(chunk);
      }
      const body = JSON.parse(Buffer.concat(chunks));
      const step = ++model.count;
      const data = await model.respond(body);
      if (data === null) {
        // Deliberately interrupt a controlled model request after it has been observed.
        res.destroy();
      } else if (data?.rejectRequest) {
        res.writeHead(400, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { message: "Test execution rejected." } }));
      } else if (data?.retryAfter) {
        res.writeHead(429, { "Retry-After": data.retryAfter, "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: { message: "Replay rate limit" } }));
      } else if (data?.choices) {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(data));
      } else {
        res.writeHead(200, { "Content-Type": "text/event-stream" });
        res.end(reply(data, step));
      }
    } catch (error) {
      problem ??= error;
      res.writeHead(400);
      res.end("Invalid replay request.");
    }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  try {
    return await run("http://127.0.0.1:" + server.address().port + "/v1", () => {
      if (problem) throw problem;
    });
  } finally {
    model.barrier?.resolve();
    const closed = once(server, "close");
    server.close();
    server.closeAllConnections();
    await closed;
    if (problem) throw problem;
  }
}
