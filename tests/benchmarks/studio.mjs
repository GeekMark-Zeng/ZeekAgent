// Two production Studio renderers share a native service. Each is kept offscreen
// and receives input only through the existing test-owned Chromium surfaces.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { writeFileSync } from "node:fs";
import { mkdir, mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, relative, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { checkedRuntime } from "../../evals/runners/runtime.mjs";
import { complete, rounded } from "./measurements.mjs";
import { Client, coordinator, modelName, repo, startJob } from "./native-service.mjs";
import { exactlyOne, keepScope, withLoopback } from "./release-model.mjs";

const helper = join(repo, "tests/client/helpers/hyperagent-mixed-window.cjs");
const releases = join(repo, ".dev/studio-client/releases");

async function inside(parent, path) {
  const base = await realpath(parent);
  const destination = await realpath(path);
  const remainder = relative(base, destination);
  assert.ok(remainder && !remainder.startsWith("..") && !isAbsolute(remainder));
  return destination;
}

async function snapshot() {
  const release = await inside(
    releases,
    process.env.ZEEK_STUDIO_RELEASE_ROOT ?? join(releases, "electron/win-unpacked/resources"),
  );
  const data = checkedRuntime({ release });
  data.appHash = createHash("sha256")
    .update(await readFile(join(release, "app.asar")))
    .digest("hex");
  return { release, ...data };
}

export async function seed(root, endpoint, { interactive = false } = {}) {
  assert.match(endpoint, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
  execFileSync(
    "cargo",
    ["test", "--offline", "--locked", "-p", "zeekagent-storage", "--test", "studio_workload", "--", "--ignored"],
    {
      cwd: repo,
      windowsHide: true,
      stdio: "inherit",
      timeout: 300_000,
      env: {
        ...process.env,
        ...(interactive ? { GIT_CEILING_DIRECTORIES: root, ZEEK_USER_HOME: join(root, "home") } : {}),
        ZEEK_STUDIO_WORKLOAD_ROOT: root,
        ZEEK_STUDIO_WORKLOAD_PORT: new URL(endpoint).port,
        ZEEK_STUDIO_WORKLOAD_SCENARIO: interactive ? "browser" : "release",
      },
    },
  );
}

function response(text, tool, args, name = "answer") {
  const message = { role: "assistant", content: text };
  if (tool) {
    message.tool_calls = [
      { type: "function", id: name, function: { name: tool, arguments: JSON.stringify(args) } },
    ];
  }
  return {
    id: "test_response",
    choices: [{ index: 0, message, finish_reason: tool ? "tool_calls" : "stop" }],
    usage: { prompt_tokens: 20, completion_tokens: 5, total_tokens: 25 },
  };
}

class Inspections {
  count = 0;
  plans = 0;
  active = new Set();
  calls = Array(20).fill(0);
  barrier = Promise.withResolvers();

  constructor(root) {
    this.rows = this.calls.map((_, i) => ({
      outcome: "Ledger inspection " + String(i).padStart(2, "0"),
      workspace_reference: join(root, "projects", "Mixed load - task " + ((i % 5) + 1)),
    }));
    this.quotes = this.rows.map(
      ({ workspace_reference }, i) =>
        "Read the release note for entry " + String(i).padStart(2, "0") + ' in "' + workspace_reference + '".',
    );
  }

  async respond({ messages, tools = [], max_completion_tokens }) {
    assert.equal(max_completion_tokens, 128_000);
    const first = JSON.stringify(messages[0]);
    if (first.includes("conversation title")) return response("Conversation overview");
    if (first.includes("Propose the outcomes")) {
      this.plans++;
      return response(
        JSON.stringify({
          summary: "Assign the twenty inspections",
          proposals: this.rows,
          dependencies: [],
          source_assignments: this.quotes.map((quote, i) => ({ quote, owner_index: i, participant_indices: [i] })),
        }),
      );
    }
    if (tools.some((t) => t.function.name === "resolve_task_scope")) {
      return response(null, "resolve_task_scope", keepScope, "scope");
    }
    const prompt = JSON.stringify(messages);
    const entries = new Set(Array.from(prompt.matchAll(/release note for entry (\d\d)/g), (m) => Number(m[1])));
    const entry = exactlyOne([...entries], "assigned release note");
    this.calls[entry]++;
    const observations = messages.filter((m) => m.role === "tool").map((m) => JSON.parse(m.content));
    if (!observations.length) {
      this.active.add(entry);
      const controller = new AbortController();
      try {
        await Promise.race([
          this.barrier.promise,
          sleep(90_000, null, { signal: controller.signal }).then(() => assert.fail("Held too long")),
        ]);
      } finally {
        controller.abort();
        this.active.delete(entry);
      }
      return response(null, "read_file", { path: "release.txt" }, "read");
    }
    const finding = observations[0].text.trim();
    assert.equal(finding, "Release note verified.");
    if (observations.length === 1) {
      const criterion_id = exactlyOne([...new Set(prompt.match(/criterion:[0-9a-f]{64}/g))], "criterion");
      const citations = [{ path: "release.txt", quote: finding }];
      return response(
        null,
        "submit_verification",
        { observations: [{ criterion_id, finding, citations }] },
        "checked",
      );
    }
    return response(finding);
  }
}

async function json(path) {
  try {
    return JSON.parse(await readFile(path, "utf8"));
  } catch (error) {
    if (["ENOENT", "EPERM", "EACCES"].includes(error.code)) return null;
    throw error;
  }
}

async function marker(root, name, ...windows) {
  const started = performance.now();
  while (performance.now() - started < 60_000) {
    const value = await json(join(root, name + ".json"));
    if (value) return value;
    for (const role of ["board", "history"]) {
      const failed = await json(join(root, role + "-failure.json"));
      if (failed) throw new Error(role + " window: " + failed.error);
    }
    assert.ok(
      windows.every((child) => !child.exited),
      name + ": window closed too soon",
    );
    await sleep(50);
  }
  throw new Error("Timed out waiting for " + name);
}

async function window(root, build, observer, role, run) {
  const child = await startJob(observer, [helper], {
    STUDIO_DEV_SERVER: "0",
    STUDIO_PROFILE_DIR: join(root, role === "history" ? "profile" : "board-profile"),
    ZEEK_USER_HOME: join(root, "home"),
    STUDIO_LOAD_ROLE: role,
    STUDIO_LOAD_ROOT: root,
    STUDIO_LOAD_RESOURCES: build.release,
    STUDIO_LOAD_BACKGROUND: "1",
  });
  try {
    const ready = await marker(root, role + "-ready", child);
    assert.ok(ready.sandbox && ready.bundleFiles > 2);
    assert.deepEqual(ready.rendererNode, ["undefined", "undefined"]);
    return await run(child, ready, new Client(ready.endpoint));
  } finally {
    await complete(child, () => writeFileSync(join(root, role + "-quit.json"), "{}"), 15_000);
  }
}

export function distribution(samples, key) {
  const values = samples.map((sample) => sample[key]).sort((a, b) => a - b);
  const n = values.length;
  assert.ok(n && values.every(Number.isFinite));
  return {
    samples: n,
    median: rounded((values[Math.floor((n - 1) / 2)] + values[Math.floor(n / 2)]) / 2),
    p95: rounded(values[Math.ceil(0.95 * n) - 1]),
    max: rounded(values.at(-1)),
  };
}

export function panelCommits(samples) {
  for (const sample of samples) {
    assert.ok(sample.queueMs <= sample.shellCommitMs && sample.shellCommitMs <= sample.shellMs,
      "Expected a panel update before observing its first frame");
    assert.ok(sample.shellCommitMs <= sample.detailCommitMs && sample.detailCommitMs <= sample.contentMs,
      "Expected the requested detail before observing its first frame");
  }
  return {
    shellCommitMs: distribution(samples, "shellCommitMs"),
    detailCommitMs: distribution(samples, "detailCommitMs"),
  };
}

async function waitFor(read, seconds, check) {
  const signal = AbortSignal.timeout(seconds * 1000);
  while (true) {
    const value = await read(signal);
    check();
    if (value) return value;
    await sleep(25, null, { signal });
  }
}

async function clicks(root, build, observer, model, history, first, client, check) {
  const original = await marker(root, "history-loaded", history);
  assert.ok(original.messages === 481 && original.first && original.last);
  assert.ok(original.diffRows === 80000 && original.boundaries.every((p) => p.rows > 0));
  const epoch = await client.enable(5, modelName);
  const created = await client.post(coordinator + "/objectives", {
    database_epoch: epoch,
    text: model.quotes.join("\n"),
    execution_settings: {
      model_ref: modelName,
      permission_level: "workspace_readonly",
      verification_strategy: "standard",
      harness_mode: "standard",
    },
  });
  const target = coordinator + "/objectives/" + created.objective_id;
  const plan = await waitFor(
    async (signal) => {
      const row = await client.get(target, { signal });
      return ["proposed", "blocked"].includes(row.planning?.status) && row;
    },
    8,
    check,
  );
  assert.equal(plan.work_item_count, 20);
  assert.equal(plan.unassigned_required, 0);
  await waitFor(() => model.active.size === 5, 30, check);
  const held = new Set(model.active);
  assert.equal(new Set(Array.from(held, (i) => i % 5)).size, 5);
  const external = join(root, "board-profile");
  await mkdir(external);
  await writeFile(
    join(external, "connection.json"),
    JSON.stringify({ mode: "external", endpoint: client.endpoint }),
  );
  return window(root, build, observer, "board", async (board, second, peer) => {
    assert.equal(peer.endpoint, client.endpoint);
    const rows = await marker(root, "board-loaded", history, board);
    const outcomes = new Set(model.rows.map((r) => r.outcome));
    assert.deepEqual(new Set(rows.outcomes), outcomes);
    const tasks = await client.tasks(plan.id);
    assert.equal(tasks.length, 20);
    assert.equal((await client.capacity()).available, 0);
    await writeFile(join(root, "measure.json"), "{}");
    const { samples } = await marker(root, "board-measured", history, board);
    const concurrent = await marker(root, "history-measured", history, board);
    const clock = await marker(root, "clock", history, board);
    assert.equal(clock.events.length, 24);
    assert.equal(clock.intervals.length, 12);
    const taps = clock.events.flatMap((s) => s.timings).filter((t) => t.type === "click");
    await writeFile(join(root, "switch.json"), "{}");
    const restored = await marker(root, "switched", history, board);
    assert.ok(restored.first && restored.last && restored.messages === 481);
    assert.deepEqual(model.active, held);
    assert.equal((await client.get(coordinator)).database_epoch, epoch);
    assert.deepEqual(await client.tasks(plan.id), tasks);
    assert.equal(concurrent.final.messages, 481);
    assert.deepEqual(new Set(concurrent.scrolls.map((s) => s.end)), new Set([false, true]));
    assert.equal(samples.length, 24);
    assert.ok(samples.every((sample) => sample.trusted));
    assert.deepEqual(new Set(samples.map((sample) => sample.outcome)), outcomes);
    const released = performance.now();
    model.barrier.resolve();
    const goal = await waitFor(
      async (signal) => {
        const row = await client.get(target, { signal });
        if (row.closure === "completed") return row;
        const page = await client.get(coordinator + "/notifications", { signal });
        assert.ok(page.items.every((item) => item.purpose !== "blocked"));
        await sleep(125, null, { signal });
        return null;
      },
      90,
      check,
    );
    const elapsed = performance.now() - released;
    assert.equal(goal.completion.outcome_count, 20);
    const finished = await client.tasks(plan.id);
    const details = await Promise.all(finished.map((task) => client.get(coordinator + "/tasks/" + task.id)));
    assert.equal(new Set(details.map((task) => task.workspace_id)).size, 5);
    const runs = new Set(details.map((task) => task.run_id));
    assert.equal(details.length, 20);
    assert.equal(runs.size, 20);
    for (const run of runs) {
      const row = await client.get("/runs/" + run);
      assert.equal(row.execution_limit.permission_level, "workspace_readonly");
      assert.equal(row.status, "succeeded");
      const acceptance = row.phases.find((p) => p.details?.reports)?.details.reports.acceptance;
      assert.equal(acceptance?.report?.status, "passed");
    }
    assert.equal((await client.capacity()).available, 5);
    assert.equal(model.plans, 1);
    assert.ok(model.calls.every((count) => count === 3));
    const metrics = [
      "expandedMs",
      "detailMs",
      "serviceWaitMs",
      "renderWaitMs",
      "frameIntervalMs",
      "queueMs",
      "shellMs",
      "contentMs",
      "otherMs",
    ];
    return {
      messages: 481,
      diffRows: 80000,
      concurrentScrolls: concurrent.scrolls.length,
      tasks: 20,
      workspaces: 5,
      concurrent: 5,
      releaseSeconds: rounded(elapsed / 1000),
      httpRequests: samples.reduce((n, sample) => n + sample.taskRequests, 0),
      verifiedDetails: samples.filter(sample => sample.verifiedDetail).length,
      electron: first.electron,
      displayHz: second.refreshHz,
      idleFrameMs: distribution(
        clock.intervals.map((ms) => ({ ms })),
        "ms",
      ),
      clickToPaintMs: taps.length ? distribution(taps, "duration") : null,
      clickHandlingMs: taps.length ? distribution(taps, "processingMs") : null,
      longFrames: clock.events.reduce((n, sample) => n + sample.frames.length, 0),
      ...panelCommits(samples),
      ...Object.fromEntries(metrics.map((name) => [name, distribution(samples, name)])),
    };
  });
}

export async function studio(scratch, observer) {
  const build = await snapshot();
  const parent = await realpath(join(repo, ".dev/studio-client/tmp"));
  assert.equal(dirname(scratch), parent);
  const root = await mkdtemp(join(parent, "native-mixed-"));
  try {
    const model = new Inspections(root);
    const result = await withLoopback(model, async (endpoint, check) => {
      await seed(root, endpoint);
      return window(root, build, observer, "history", async (history, first, client) => {
        try {
          return await clicks(root, build, observer, model, history, first, client, check);
        } finally {
          model.barrier.resolve();
        }
      });
    });
    assert.deepEqual(await snapshot(), build);
    const log = await readFile(join(root, "profile/logs/studio-dev.log"), "utf8");
    const events = log
      .split("\n")
      .filter((line) => line.trim())
      .map((line) => JSON.parse(line));
    const ready = exactlyOne(
      events.filter((event) => event.event === "service_ready"),
      "service startup",
    ).fields;
    assert.ok(ready.service_pid > 0 && ready.pid > 0);
    Object.assign(result, {
      server: ready.service_pid,
      supervisor: ready.pid,
      requests: model.count,
      appHash: build.appHash,
    });
    assert.equal(result.verifiedDetails, 24, "Each click needs exactly one successful current detail read");
    assert.ok(result.expandedMs.p95 <= 60 && result.detailMs.p95 <= 100, JSON.stringify(result));
    return result;
  } finally {
    assert.equal(await inside(parent, root), root);
    await rm(root, { recursive: true, maxRetries: 5, retryDelay: 200 });
  }
}
