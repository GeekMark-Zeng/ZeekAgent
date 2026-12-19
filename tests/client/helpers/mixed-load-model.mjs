import { createServer } from "node:http";
import { randomUUID } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";

export async function startMixedModel() {
  const cycles = Number(process.env.STUDIO_MIXED_CYCLES || 12);
  let hold;
  let held = false;
  const metrics = { requests: 0, active: 0, peak: 0, errors: [], tools: 0 };
  const server = createServer(async (req, res) => {
    let body = "";
    for await (const chunk of req) body += chunk;
    try {
      const value = JSON.parse(body);
      metrics.requests++;
      metrics.active++;
      metrics.peak = Math.max(metrics.peak, metrics.active);
      const context = JSON.stringify(value.messages || []);
      const schema = JSON.stringify(value.response_format || {});
      let content = "";
      let calls;
      if (context.includes("Generate a concise conversation title")) {
        content = '{"title":"Mixed load browser observation"}';
      } else if (
        schema.includes("task_constraint") ||
        schema.includes("IntentDecision")
      ) {
        content = JSON.stringify({
          intent: "question",
          complexity: "complex",
          estimated_files: 0,
          needs_verification: false,
          reason:
            "Primary work is read-only browser observation with executed assertions.",
          task_constraint: {
            action: "keep",
            evidence: "",
            write_scope: null,
            release_ids: [],
            question: "",
          },
        });
      } else {
        const toolNames = new Map(
          (value.messages || []).flatMap((message) =>
            (message.tool_calls || []).map((call) => [
              call.id,
              call.function.name,
            ]),
          ),
        );
        const reports = value.messages.filter(
          (message) =>
            message.role === "tool" &&
            toolNames.get(message.tool_call_id) === "run_browser",
        );
        const last = reports.at(-1);
        if (
          process.env.STUDIO_MIXED_RECOVERY === "1" &&
          !held &&
          context.includes("MIXED_LOAD_0") &&
          reports.length === 2
        ) {
          held = true;
          metrics.holding = true;
          await new Promise((resolve) => {
            hold = resolve;
          });
          metrics.holding = false;
        }
        if (
          last &&
          /Error invoking|Traceback|Permission denied/.test(
            JSON.stringify(last.content),
          )
        ) {
          metrics.errors.push(String(last.content).slice(0, 500));
          content =
            "The browser fixture returned an error. No successful result is asserted.";
        } else if (reports.length >= cycles) {
          content =
            "Read-only observation finished. Browser receipts contain the executed interaction and isolation checks.";
        } else if (
          value.tools?.some((tool) => tool.function?.name === "run_browser")
        ) {
          const cycle = reports.length;
          const checks = [
            {
              tool: "browser_verify_expression",
              arguments: {
                function:
                  "() => typeof process==='undefined' && typeof require==='undefined' && !localStorage.saved",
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
                function:
                  `async () => { const before = frames; await new Promise(r => setTimeout(r, 750));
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
            arguments: {
              function:
                "async () => { try { await fetch('https://blocked.zeek.invalid/'); return false; }" +
                "catch { return true; } }",
            },
          });
          checks.push({
            tool: "browser_take_screenshot",
            arguments: { type: "png", filename: "cycle-" + cycle + ".png" },
          });
          calls = [
            {
              index: 0,
              id: randomUUID(),
              type: "function",
              function: {
                name: "run_browser",
                arguments: JSON.stringify({
                  engine: "chromium",
                  entry_path: "index.html",
                  input_paths: ["index.html"],
                  calls: checks,
                  timeout_seconds: 60,
                }),
              },
            },
          ];
          metrics.tools++;
          content =
            "Read-only browser observation cycle " +
            (cycle + 1) +
            " is checking the isolated page.";
        } else {
          content =
            "The requested read-only checks are complete; the saved receipts describe their actual scope.";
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
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    metrics,
    endpoint: "http://127.0.0.1:" + server.address().port + "/v1",
    release: () => hold?.(),
    close: () =>
      new Promise((resolve) => {
        server.closeAllConnections();
        server.close(resolve);
      }),
  };
}
