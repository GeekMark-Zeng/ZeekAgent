// Opt-in model evaluation. The service account is never modified. Only the native
// grader executes a generated project, with a read-only workspace grant.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdir, open, readFile, realpath, rename, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { parseArgs, promisify } from "node:util";
import { cases, materialize } from "../suites/cases.mjs";
import { expectedInventory, grade, inventory } from "../scoring/grading.mjs";
import { compare, suite, validatePlan } from "../scoring/reports.mjs";
import { buildHelper } from "./build.mjs";

const terminal = new Set(["succeeded", "failed", "cancelled"]);
const blocked = new Set(["waiting_approval", "waiting_input", "paused", "recovery_required"]);
const json = (value) => JSON.stringify(value, null, 2) + "\n";

export function localOrigin(value) {
  const url = new URL(value);
  if (
    !["http:", "https:"].includes(url.protocol) ||
    !["127.0.0.1", "localhost", "[::1]"].includes(url.hostname) ||
    url.pathname !== "/" ||
    url.search ||
    url.hash ||
    url.username ||
    url.password
  ) {
    throw new Error("Select a loopback service origin with no credentials, path or query.");
  }
  return url.origin;
}

function client(origin, signal) {
  return async (path, { body, key, version, optional } = {}) => {
    const response = await fetch(origin + "/api/v1" + path, {
      method: body ? "POST" : "GET",
      redirect: "error",
      signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
      ...(body && {
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": key ?? randomUUID(),
          ...(version !== undefined ? { "If-Match": '"' + version + '"' } : {}),
        },
        body: JSON.stringify(body),
      }),
    });
    if (!response.ok) {
      await response.body?.cancel();
      if (response.status === 404 && optional) return null;
      throw new Error("Failed service request: " + response.status);
    }
    return response.json();
  };
}

async function settle(origin, path) {
  const controller = AbortSignal.timeout(15_000);
  const request = client(origin, controller);
  try {
    const current = await request(path);
    if (terminal.has(current.status)) return current.status;
    await request(path + "/cancel", {
      version: current.version,
      body: {
        expected_version: current.version,
        expected_generation: current.generation,
        reason: "Evaluation stopped at a blocked state or timeout.",
      },
    });
    while (true) {
      const { status } = await request(path);
      if (terminal.has(status)) return status;
      await sleep(100, null, { signal: controller });
    }
  } catch {
    return "unconfirmed";
  }
}

async function attempts(request, path) {
  const seen = new Set(),
    result = new Map();
  const params = new URLSearchParams({ limit: "200" });
  for (let n = 0; n < 100; n++) {
    const page = await request(path + "/attempts?" + params);
    for (const item of page.items) result.set(item.id, item);
    if (!page.next_cursor) return [...result.values()];
    assert.ok(!seen.has(page.next_cursor), "Repeated attempt cursor");
    seen.add(page.next_cursor);
    params.set("cursor", page.next_cursor);
    params.set("snapshot_cursor", page.snapshot_cursor);
  }
  throw new Error("Too many attempt pages");
}

async function trial({ origin, model, timeout, grader }, project, folder, repeat) {
  await materialize(project, folder);
  const id = project.id;
  const root = await realpath(folder);
  const result = { case: id, repeat, passed: false, status: "error", usage: null };
  const started = performance.now();
  const signal = AbortSignal.timeout(timeout);
  const request = client(origin, signal);
  let runPath;
  try {
    const workspace = await request("/workspaces", {
      body: { name: "Eval " + id + " " + repeat, root_path: root },
    });
    result.workspace_id = workspace.id;
    assert.deepEqual(await inventory(root), expectedInventory(project));
    result.session_request_key = randomUUID();
    result.status = "dispatch_unconfirmed";
    const created = await request("/sessions", {
      body: {
        workspace_id: workspace.id,
        execution_mode: "trusted_local",
        permission_level: "workspace_full",
        model_ref: model,
        input: { content_blocks: [{ type: "text", text: project.prompt }] },
      },
      key: result.session_request_key,
    });
    const session = created.session.id;
    Object.assign(result, { session_id: session, run_id: created.run.run_id, title_job_id: created.title_job_id });
    runPath = "/runs/" + encodeURIComponent(result.run_id);
    const sessionPath = "/sessions/" + encodeURIComponent(session);
    while (true) {
      const { working_copy_id } = await request(sessionPath);
      if (working_copy_id) {
        const work = await request("/working-copies/" + encodeURIComponent(working_copy_id));
        if (work.status === "ready") {
          assert.equal(work.session_id, session);
          assert.equal(work.workspace_id, workspace.id);
          assert.equal(await realpath(work.root_path), root);
          break;
        }
        assert.ok(!["failed", "unavailable"].includes(work.status));
      }
      await sleep(100, null, { signal });
    }
    result.status = "running";
    while (true) {
      const run = await request(runPath);
      if (terminal.has(run.status) || blocked.has(run.status)) {
        Object.assign(result, { status: run.status, usage: run.usage ?? null, config_digest: run.config_digest });
        break;
      }
      await sleep(100, null, { signal });
    }
    if (!terminal.has(result.status)) return result;
    const history = await attempts(request, runPath);
    result.model_calls = history.filter((a) => a.kind === "model").length;
    result.tool_calls = history.filter((a) => a.kind === "tool").length;
    result.observed_models = [...new Set(history.map((a) => a.model_ref).filter(Boolean))].sort();
    const context = await request(sessionPath + "/context", { optional: true });
    if (context) {
      result.context = Object.fromEntries(
        ["model_ref", "reasoning_effort", "context_window_tokens", "max_input_tokens", "max_output_tokens"].map(
          (name) => [name, context[name]],
        ),
      );
    }
    if (result.status === "succeeded") {
      result.grading = await grade(id, root, async (path, name) => {
        const { stdout } = await promisify(execFile)(grader, [path, name], {
          encoding: "utf8",
          windowsHide: true,
          timeout: 30_000,
          maxBuffer: 65536,
        });
        return JSON.parse(stdout);
      });
      result.passed = result.grading.passed && (id !== "greeting" || result.tool_calls === 0);
    }
  } catch (error) {
    result.error = error.name;
  } finally {
    if (runPath && !terminal.has(result.status)) result.cleanup = await settle(origin, runPath);
    result.elapsed_seconds = Math.round(performance.now() - started) / 1000;
  }
  return result;
}

export async function runSuite(options) {
  const origin = localOrigin(options.url);
  const names = options.cases ?? [...cases.keys()];
  const repeats = Number(options.repeats ?? 3);
  const model = options["model-ref"]?.trim();
  const timeout = Number(options["timeout-seconds"] ?? 600) * 1000;
  validatePlan(names, repeats);
  assert.ok(Number.isSafeInteger(timeout) && timeout > 0 && timeout <= 3600000);
  assert.ok(model && options.conditions?.trim() && options.label?.trim() && options["work-root"]);
  assert.equal(process.platform, "win32", "Run evaluated projects in the Windows sandbox");
  const grader = buildHelper("zeekagent-grade");
  const health = await client(origin, AbortSignal.timeout(8000))("/health");
  const root = resolve(options["work-root"]);
  await mkdir(root);
  const report = {
    suite,
    model_ref: model,
    cases: names,
    repeats,
    label: options.label,
    conditions: options.conditions,
    evaluation_mode: "trusted_local",
    results: [],
    service_version: health.service_version,
    real_model_quality_claim: false,
  };
  for (let repeat = 1; repeat <= repeats; repeat++) {
    for (const name of names) {
      const entry = await trial(
        { origin, model, timeout, grader },
        cases.get(name),
        join(root, name + "-" + repeat),
        repeat,
      );
      report.results.push(entry);
      if (entry.status === "dispatch_unconfirmed" || entry.cleanup === "unconfirmed") report.incomplete = true;
      const pending = join(root, "progress-" + randomUUID() + ".json");
      await writeFile(pending, json(report), { flag: "wx" });
      await rename(pending, join(root, "progress.json"));
      if (report.incomplete) return report;
    }
  }
  return report;
}

if (import.meta.main) {
  const [action, ...args] = process.argv.slice(2);
  if (action === "list" && !args.length) {
    console.log(json([...cases.values()].map(({ id, prompt }) => ({ id, prompt }))));
  } else {
    const { values, positionals } = parseArgs({
      args,
      allowPositionals: true,
      options: {
        ...Object.fromEntries(
          ["output", "url", "model-ref", "work-root", "label", "conditions", "repeats", "timeout-seconds"].map(
            (key) => [key, { type: "string" }],
          ),
        ),
        cases: { type: "string", multiple: true },
      },
    });
    assert.ok((action === "run" && !positionals.length) || (action === "compare" && positionals.length === 2));
    const output = await open(values.output, "wx");
    try {
      const report =
        action === "run"
          ? await runSuite(values)
          : compare(
              ...(await Promise.all(positionals.map(async (file) => JSON.parse(await readFile(file, "utf8"))))),
            );
      await output.writeFile(json(report));
      if (report.incomplete) process.exitCode = 1;
    } catch (error) {
      await output.writeFile(json({ incomplete: true, error: error.name }));
      throw error;
    } finally {
      await output.close();
    }
  }
}
