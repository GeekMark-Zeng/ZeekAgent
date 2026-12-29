import { createServer } from "node:http";
import { once } from "node:events";
import blockedPorts from "../../../contracts/api/fetch-blocked-ports.json" with { type: "json" };
import { randomUUID } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import { keepScope, receipt } from "../../benchmarks/release-model.mjs";

const proposal = (name, args) => [
  {
    index: 0,
    id: randomUUID(),
    type: "function",
    function: { name, arguments: JSON.stringify(args) },
  },
];

function passages(index, cycles) {
  return [
    "MIXED_LOAD_" + index + ": Read-only: perform " + cycles + " browser observation cycles on index.html.",
    "Verify trusted keyboard/click input, local storage, continuous animation, clean context isolation " +
      "and denied external network access.",
    "Save screenshots and report the observed receipts.",
    "Do not modify source files.",
  ];
}

export const mixedPrompt = (index, cycles) => passages(index, cycles).join(" ");

function observationsFor(criteria, cycle) {
  const checks = [
    {
      tool: "browser_verify_expression",
      requirement: criteria[0],
      arguments: {
        function: "() => typeof process==='undefined' && typeof require==='undefined' && !localStorage.saved",
      },
    },
  ];
  for (let i = 0; i < 8; i++) {
    checks.push({
      tool: "browser_click",
      arguments: { target: "#step" },
    });
    checks.push({
      tool: "browser_verify_expression",
      arguments: {
        function: `async () => { const before = frames; await new Promise(r => setTimeout(r, 750));
                    if (clicks === ${i + 1} && frames > before && localStorage.saved === '${i + 1}') return true;
                    throw new Error('Mixed-load browser observation ' + JSON.stringify({
                      expected: ${i + 1}, clicks, before, after: frames, saved: localStorage.saved,
                      visibility: document.visibilityState
                    }));
                  }`,
      },
    });
  }
  checks.push({
    tool: "browser_press_key",
    arguments: { key: "ArrowRight", hold_ms: 150 },
  });
  checks.push({
    tool: "browser_verify_expression",
    arguments: { function: "() => keys>0" },
  });
  checks.push({
    tool: "browser_verify_expression",
    requirement: criteria[1],
    arguments: {
      function:
        "async () => { const prior=frames; try { await fetch('https://blocked.zeek.invalid/'); return false; }" +
        "catch { await new Promise(r=>requestAnimationFrame(r)); " +
        "return frames>prior && keys>0 && clicks===8 && localStorage.saved==='8'; } }",
    },
  });
  checks.push({
    tool: "browser_take_screenshot",
    arguments: { type: "png", filename: "cycle-" + cycle + ".png" },
  });
  checks.push(
    {
      tool: "browser_verify_text_visible",
      arguments: { text: "8" },
      requirement: criteria[2],
    },
    {
      tool: "browser_verify_expression",
      arguments: { function: "() => typeof require==='undefined' && typeof process==='undefined'" },
      requirement: criteria[3],
    },
  );
  return checks;
}

function review(messages, criteria, cycles, receipts) {
  const missing = (reason) => proposal("report_missing_evidence", { reason });
  const packet = JSON.parse(messages[1].content);
  const { assigned, current_execution: observed, changed_files: changes } = packet;
  if (assigned.length !== criteria.length || !criteria.every((text, i) => assigned[i].requirement === text)) {
    return missing("The supplied requirements do not identify the assigned interactive fixture.");
  }
  if (
    changes.length ||
    observed.length !== cycles ||
    receipts?.size !== cycles ||
    new Set(observed.map((row) => row.process_id)).size !== cycles ||
    !observed.every((row) => receipts.has(row.process_id) && row.inputs.includes("index.html"))
  ) {
    return missing("Expected a complete set of successful receipts on the original page.");
  }
  const calls = observationsFor(criteria, 0);
  const steps = criteria.map((text) => calls.findIndex((c) => c.requirement === text));
  const observations = [
    "Every isolated page started with empty storage and without Node access.",
    "Eight trusted clicks advanced the count while frames moved, the key was trusted, and the external request failed.",
    "The screenshot action completed with the eight-click count still visible.",
    "The sandbox exposed no file API, and the original file has no recorded change.",
  ];
  if (!steps.every((step) => step >= 0 && observed.every((row) => row.browser_steps.includes(step)))) {
    return missing("A required assertion is absent from the verified process receipts.");
  }
  // The report accepts up to 32 references per assertion. Validate every
  // cycle above even when a longer interactive trial exceeds this limit.
  const selected = observed.slice(-32);
  const refs = { dependency_paths: ["index.html"], process_ids: selected.map((row) => row.process_id) };
  return proposal("submit_verification", {
    status: "passed",
    findings: [],
    affected_paths: [],
    summary: cycles + " isolated browser cycles completed.",
    ...refs,
    acceptance_items: assigned.map(({ requirement, label }, index) => ({
      requirement,
      source_passage_ids: [label],
      status: "passed",
      ...refs,
      evidence: observations[index],
      scenario: {
        given: "A fresh read-only copy of index.html",
        when:
          "Start the animation, click eight times, press Right, " +
          "attempt an external request and capture a screenshot.",
        then: observations[index],
        oracle: requirement,
        observed: observations[index],
        assertions: selected.map((row) => ({ process_id: row.process_id, browser_step: steps[index] })),
      },
    })),
  });
}

async function listenForFetch(handler) {
  const rejected = [];
  try {
    // Keep rejected sockets bound so the next OS allocation cannot reuse them.
    for (let i = 0; i < 8; i++) {
      const server = createServer();
      server.listen(0, "127.0.0.1");
      await once(server, "listening");
      const { port } = server.address();
      if (!blockedPorts.includes(port)) {
        server.on("request", handler);
        return { server, port };
      }
      rejected.push(server);
    }
    throw new Error("No Fetch-compatible model port was available.");
  } finally {
    await Promise.all(rejected.map((server) => new Promise((resolve) => {
      server.close(resolve);
      server.closeAllConnections();
    })));
  }
}

export async function startMixedModel({
  cycles = Number(process.env.STUDIO_MIXED_CYCLES || 12),
  recovery = process.env.STUDIO_MIXED_RECOVERY === "1",
} = {}) {
  if (!Number.isSafeInteger(cycles) || cycles < 1) throw new Error("Expected a positive number of browser cycles.");
  if (recovery && cycles < 3) throw new Error("Recovery requires a third browser cycle after the paused checkpoint.");
  const metrics = { requests: 0, active: 0, peak: 0, errors: [], tools: 0, recoveryReads: 0 };
  const issued = new Map();
  const { server, port } = await listenForFetch(async (req, res) => {
    metrics.requests++;
    metrics.active++;
    metrics.peak = Math.max(metrics.peak, metrics.active);
    let body = "";
    try {
      for await (const chunk of req) body += chunk;
      const value = JSON.parse(body);
      const context = JSON.stringify(value.messages || []);
      const offered = new Set(value.tools?.map((tool) => tool.function?.name));
      const index = context.match(/MIXED_LOAD_(\d+)/)?.[1];
      const criteria = passages(index, cycles);
      let content = "";
      let calls;
      if (context.includes("conversation title")) {
        content = "Mixed load browser observation";
      } else if (offered.has("resolve_task_scope")) {
        calls = proposal("resolve_task_scope", keepScope);
      } else if (offered.has("submit_verification") && offered.has("report_missing_evidence")) {
        calls = review(value.messages, criteria, cycles, issued.get(index));
      } else {
        const toolNames = new Map(
          (value.messages || []).flatMap((message) =>
            (message.tool_calls || []).map((call) => [call.id, call.function.name]),
          ),
        );
        const reports = value.messages.filter(
          (message) => message.role === "tool" && toolNames.get(message.tool_call_id) === "run_browser",
        );
        const last = reports.at(-1);
        const result = last && receipt([last]);
        const valid = result && result.exit_code === 0 && result.process_id && result.artifacts?.length;
        if (valid) {
          if (!issued.has(index)) issued.set(index, new Set());
          issued.get(index).add(result.process_id);
        }
        if (last && !valid) {
          metrics.errors.push("Missing successful browser or screenshot receipt.");
          content = "The browser fixture returned an error. No successful result is asserted.";
        } else if (
          recovery &&
          metrics.recoveryReads < 3 &&
          context.includes("MIXED_LOAD_0") &&
          reports.length === 2 &&
          offered.has("read_file")
        ) {
          // Trigger a pause on settled, read-only errors. Cancelling a request in
          // flight has unknown effects and must never be used for a positive resume.
          metrics.recoveryReads++;
          calls = proposal("read_file", { path: "missing-for-recovery.txt" });
        } else if (reports.length >= cycles) {
          const ids = [...issued.get(index)];
          if (ids.length !== cycles) throw new Error("Unexpected number of distinct browser receipts.");
          content =
            "Recorded " +
            cycles +
            " successful browser cycles with trusted inputs, animation, isolated storage, " +
            "blocked external fetch and screenshots. Receipts: " +
            ids.join(", ") +
            ".";
        } else if (offered.has("run_browser")) {
          const cycle = reports.length;
          const checks = observationsFor(criteria, cycle);
          calls = proposal("run_browser", {
            engine: "chromium",
            entry_path: "index.html",
            input_paths: ["index.html"],
            calls: checks,
            timeout_seconds: 60,
          });
          metrics.tools++;
          content = "Read-only browser observation cycle " + (cycle + 1) + " is checking the isolated page.";
        } else if (offered.has("search_tools") && ![...toolNames.values()].includes("search_tools")) {
          calls = proposal("search_tools", { query: "run_browser", load: true });
        } else {
          metrics.errors.push("Missing authorized browser or review tools.");
          content = "Unable to complete the observation with the tools offered.";
        }
      }
      res.writeHead(200, { "content-type": "text/event-stream" });
      const base = {
        id: randomUUID(),
        object: "chat.completion.chunk",
        created: 1,
        model: "mixed-model",
      };
      const frame = (delta) =>
        res.write(
          "data: " +
            JSON.stringify({
              ...base,
              choices: [{ index: 0, delta, finish_reason: null }],
            }) +
            "\n\n",
        );
      for (let offset = 0; offset < content.length; offset += 16) {
        frame({
          role: "assistant",
          content: content.slice(offset, offset + 16),
        });
        await sleep(35);
      }
      if (calls) frame({ tool_calls: calls });
      res.end(
        "data: " +
          JSON.stringify({
            ...base,
            choices: [
              {
                index: 0,
                delta: {},
                finish_reason: calls ? "tool_calls" : "stop",
              },
            ],
            usage: {
              prompt_tokens: 1000,
              completion_tokens: 100,
              total_tokens: 1100,
            },
          }) +
          "\n\ndata: [DONE]\n\n",
      );
    } catch (error) {
      metrics.errors.push(String(error));
      if (!res.headersSent) res.writeHead(500);
      res.end();
    } finally {
      metrics.active--;
    }
  });
  return {
    metrics,
    endpoint: "http://127.0.0.1:" + port + "/v1",
    close: () =>
      new Promise((resolve) => {
        server.closeAllConnections();
        server.close(resolve);
      }),
  };
}
