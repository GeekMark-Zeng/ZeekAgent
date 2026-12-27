import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { constants, PerformanceObserver } from "node:perf_hooks";
import { DatabaseSync } from "node:sqlite";
import { setTimeout as sleep } from "node:timers/promises";
import { checkedRuntime } from "../../evals/runners/runtime.mjs";
import { recorded } from "./replay.mjs";
import { Board, ReleaseModel, exactlyOne, withLoopback } from "./release-model.mjs";
import { combined, peaks, rounded, summary, verifyRestart } from "./measurements.mjs";
import { coordinator, initialize, paired } from "./native-service.mjs";

const objectives = coordinator + "/objectives";
const slots = 24;
const modelLimit = 10;
const projects = 14;

function column(db, sql, ...args) {
  return Object.values(db.prepare(sql).get(...args))[0];
}

function open(path, readOnly = true) {
  const db = new DatabaseSync(path, { readOnly });
  db.exec("PRAGMA busy_timeout=3000");
  return db;
}

function integrity(path, expected) {
  const db = open(path);
  try {
    assert.equal(column(db, "PRAGMA integrity_check"), "ok");
    assert.deepEqual(db.prepare("PRAGMA foreign_key_check").all(), []);
    assert.equal(column(db, "SELECT count(*) FROM zeek_runs"), expected);
    assert.equal(column(db, "SELECT count(*) FROM zeek_runs WHERE status='succeeded'"), expected);
  } finally {
    db.close();
  }
}

async function diagnose(path, run) {
  const db = open(path);
  try {
    return await run(db);
  } catch (error) {
    for (const [table, state] of [
      ["zeek_jobs", "status"],
      ["zeek_hyper_objectives", "closure"],
      ["zeek_runs", "status"],
      ["zeek_hyper_work_items", "state"],
    ]) {
      console.error(table, db.prepare("SELECT " + state + ",COUNT(*) AS total FROM " + table + " GROUP BY 1").all());
    }
    throw error;
  } finally {
    db.close();
  }
}

function submit(client, board, epoch, cycle, signal) {
  const body = {
    database_epoch: epoch,
    text: board.quotes.join("\n"),
    execution_settings: { permission_level: "workspace_full" },
  };
  return client.post(objectives, body, "board-" + cycle, 202, { signal });
}

function objective(client, id, signal) {
  return client.get(objectives + "/" + id + "?plan_view=summary", { signal });
}

async function verifyBoard(db, client, id, board, reports) {
  const state = await objective(client, id);
  assert.equal(state.closure, "completed");
  assert.equal(state.completion.outcome_count, board.paths.length);
  const tasks = await client.tasks(id);
  assert.equal(tasks.length, board.paths.length);
  const owners = new Map(tasks.map((task) => [task.workspace_name, task.id]));
  const requirements = (await client.get(objectives + "/" + id + "/requirements")).items;
  const verified = requirements.filter((row) => row.state === "local_verified").map((row) => row.text);
  assert.deepEqual(verified.sort(), [...board.quotes].sort());
  const runs = new Set();
  const actual = new Set();
  for (const [i, path] of board.paths.entries()) {
    const task = owners.get(basename(dirname(path)));
    assert.ok(task);
    const detail = await client.get(coordinator + "/tasks/" + task);
    assert.equal(detail.id, task);
    assert.ok(detail.run_id);
    runs.add(detail.run_id);
    actual.add(JSON.stringify([task, detail.run_id, board.report(i)]));
  }
  assert.equal(runs.size, tasks.length);
  if (reports) {
    const rows = db
      .prepare(
        "SELECT work_item_id, run_id, summary FROM zeek_hyper_workspace_reports " +
          "WHERE kind='result' AND objective_id=?",
      )
      .all(id);
    assert.equal(rows.length, board.paths.length);
    assert.deepEqual(new Set(rows.map((r) => JSON.stringify([r.work_item_id, r.run_id, r.summary]))), actual);
  }
  const process = db.prepare("SELECT run_id,status FROM zeek_processes WHERE id=?").get(board.browserProcess);
  assert.ok(runs.has(process.run_id));
  assert.equal(process.status, "exited");
  assert.equal(column(db, "SELECT count(*) FROM zeek_processes WHERE run_id=?", process.run_id), 1);
  assert.equal(
    column(db, "SELECT count(*) FROM zeek_hyper_notifications WHERE objective_id=? AND purpose='final'", id),
    1,
  );
  return runs;
}

function claimLatency(db) {
  const events = db
    .prepare(
      "SELECT MIN(CASE WHEN type='run.created' THEN committed_at END) AS created, " +
        "MIN(CASE WHEN type='run.status' AND json_extract(payload_json,'$.status')='running' THEN committed_at END) " +
        "AS claimed FROM zeek_events WHERE type IN ('run.created','run.status') AND run_id IS NOT NULL GROUP BY run_id",
    )
    .all();
  assert.equal(events.length, projects * 2);
  const millis = (iso) => {
    // Keep the same microsecond precision as the original data series.
    const match = /^(.+T\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)$/.exec(iso);
    assert.ok(match);
    return Date.parse(match[1] + match[3]) + Number((match[2] ?? "").padEnd(6, "0").slice(0, 6)) / 1000;
  };
  return summary(events.map(({ claimed, created }) => millis(claimed) - millis(created)));
}

async function observe(db, client, model, epoch, check, snapshot) {
  const start = performance.now();
  const signal = AbortSignal.timeout(120_000);
  const pauses = [],
    delays = [],
    requests = [];
  const peak = peaks(start);
  let high = 0;
  let last = start;
  const observer = new PerformanceObserver((list) => {
    for (const event of list.getEntries()) {
      if (event.detail.kind === constants.NODE_PERFORMANCE_GC_MAJOR) pauses.push(event.duration);
    }
  });
  observer.observe({ entryTypes: ["gc"] });
  const timer = setInterval(() => {
    const now = performance.now();
    delays.push(Math.max(0, now - last - 20));
    last = now;
  }, 20);
  let running = true,
    failed;
  const watcher = (async () => {
    while (running) {
      peak.add(await snapshot());
      await sleep(50);
    }
  })().catch((error) => {
    failed = error;
  });
  try {
    const responses = await Promise.all(model.boards.map((board, i) => submit(client, board, epoch, i, signal)));
    const ids = responses.map((r) => r.objective_id);
    assert.equal(new Set(ids).size, 2);
    while (true) {
      check();
      if (failed) throw failed;
      const tick = performance.now();
      const state = await client.capacity({ signal });
      requests.push(performance.now() - tick);
      assert.ok(state.managed_executing + state.managed_reserved <= slots);
      high = Math.max(high, state.managed_executing);
      if (state.managed_executing === slots && model.waiting === modelLimit) model.barrier.resolve();
      assert.equal(column(db, "SELECT count(*) FROM zeek_runs WHERE status IN ('failed','cancelled')"), 0);
      if (column(db, "SELECT count(*) FROM zeek_hyper_objectives WHERE closure='completed'") === 2) break;
      await sleep(200, null, { signal });
    }
    const seconds = rounded((performance.now() - start) / 1000);
    signal.throwIfAborted();
    assert.equal(high, slots);
    assert.equal(model.peak, modelLimit);
    const first = await verifyBoard(db, client, ids[0], model.boards[0], true);
    const second = await verifyBoard(db, client, ids[1], model.boards[1], true);
    const verified = new Set([...first, ...second]).size;
    assert.equal(verified, 28);
    assert.equal((await client.capacity()).available, slots);
    assert.equal(model.count, 142);
    return {
      seconds,
      verified,
      peak_runs: high,
      peak_model: model.peak,
      capacity: summary(requests),
      event_loop: summary(delays),
      full_collections: pauses.length ? summary(pauses) : null,
      service_and_browser_peak_mib: peak.result(),
      claims: claimLatency(db),
      model_requests: model.count,
    };
  } finally {
    model.barrier.resolve();
    observer.disconnect();
    clearInterval(timer);
    running = false;
    await watcher;
    if (failed) throw failed;
  }
}

export async function saturation(root, observer) {
  const profile = join(root, "service");
  const path = join(profile, "native.sqlite3");
  const model = new ReleaseModel(["Blue", "Green"].map((label) => new Board(join(root, "projects"), projects, label)));
  return withLoopback(model, async (endpoint, check) => {
    await initialize(profile, endpoint, slots);
    const result = await paired(profile, join(root, "host"), observer, async (client, service, snapshot) => {
      for (const board of model.boards) await board.register(client);
      const epoch = await client.enable(slots);
      assert.equal((await client.capacity()).available, slots);
      const start = await service.sample();
      const data = await diagnose(path, (db) => observe(db, client, model, epoch, check, snapshot));
      const end = await service.sample();
      const service_mib = combined(await snapshot()).service;
      const idle = performance.now();
      await sleep(300);
      const live_mib = combined(await snapshot());
      live_mib.delay_ms = rounded(performance.now() - idle);
      assert.equal(model.count, 142);
      return {
        ...data,
        ...end.writes,
        service_mib,
        start: start.memory,
        end: end.memory,
        live_mib,
        released_mib: live_mib.service,
        runtime: "zeekagent-server.exe",
      };
    });
    integrity(path, projects * 2);
    assert.equal(model.count, 142);
    return result;
  });
}

async function control(client, id, epoch, cycle, action, signal) {
  const start = performance.now();
  const base = objectives + "/" + id;
  for (let attempt = 0; ; attempt++) {
    const current = await client.fetch(base + "?plan_view=summary", { signal });
    const etag = current.headers.get("etag");
    await current.body.cancel();
    assert.ok(etag);
    const result = await client.fetch(base + "/" + action + "?plan_view=summary", {
      signal,
      method: "POST",
      body: { database_epoch: epoch },
      etag,
      status: [202, 412],
      id: [action, cycle, attempt].join("-"),
    });
    await result.body.cancel();
    if (result.status === 202) return rounded(performance.now() - start);
  }
}

async function submitWithContention(client, board, epoch, cycle, path) {
  const writer = open(path, false);
  let pending;
  try {
    writer.exec("BEGIN IMMEDIATE");
    let settled = false;
    pending = submit(client, board, epoch, cycle).finally(() => {
      settled = true;
    });
    pending.catch(() => {});
    await sleep(400);
    assert.equal(settled, false, "The service accepted an objective before the writer was released");
  } finally {
    try {
      writer.exec("ROLLBACK");
    } finally {
      writer.close();
    }
  }
  return pending;
}

async function completeBoard(path, db, client, board, epoch, cycle, check) {
  const rate = cycle % 3 === 1;
  board.reset(rate);
  const before = board.rateLimits;
  const start = performance.now();
  const result = await (rate
    ? submitWithContention(client, board, epoch, cycle, path)
    : submit(client, board, epoch, cycle));
  const accept_ms = rounded(performance.now() - start);
  assert.deepEqual(await submit(client, board, epoch, cycle), result);
  const id = result.objective_id;
  const signal = AbortSignal.timeout(120_000);
  const controls = [];
  let peak = 0;
  while (true) {
    check();
    const state = await objective(client, id, signal);
    const capacity = await client.capacity({ signal });
    const active = capacity.managed_executing + capacity.managed_reserved;
    assert.ok(active <= 5);
    peak = Math.max(peak, active);
    if (peak >= 2 && !controls.length) {
      for (const action of ["pause", "resume"]) controls.push(await control(client, id, epoch, cycle, action, signal));
    }
    if (state.closure === "completed") break;
    const rows = await client.tasks(id, { signal });
    assert.ok(rows.every(({ activity }) => !["failed", "review_required"].includes(activity)));
    await sleep(200, null, { signal });
  }
  signal.throwIfAborted();
  assert.equal(controls.length, 2);
  await verifyBoard(db, client, id, board, false);
  assert.equal((await client.capacity()).available, 5);
  assert.equal(column(db, "SELECT count(*) FROM zeek_runs"), 10 * (cycle + 1));
  assert.equal(board.rateLimits - before, Number(rate));
  const info = {
    cycle,
    seconds: rounded((performance.now() - start) / 1000),
    peak_seats: peak,
    peak_first_model_requests: board.peak,
    accept_ms,
    control_ms: controls,
    rate_limits: board.rateLimits - before,
    events: column(db, "SELECT max(sequence) FROM zeek_events"),
    db_bytes: statSync(path).size,
    wal_bytes: existsSync(path + "-wal") ? statSync(path + "-wal").size : 0,
  };
  console.log(JSON.stringify(info));
  return { id, info };
}

async function counters(service, snapshot) {
  const { memory, writes } = await service.sample();
  const point = await snapshot(true);
  const { handles, threads, pool_kib, tree } = point;
  assert.ok(handles > 0 && threads > 0);
  return { memory, writes: writes.writer_queue, process: combined(point).service, handles, threads, pool_kib, tree };
}

export function endurance(root, observer, profile = "burst") {
  return recorded(root, profile, async (replay) => {
    const result = await measureBoards(root, observer, replay);
    assert.equal(checkedRuntime().receiptHash, process.env.ZEEK_LOAD_MANIFEST, "Service changed during the replay");
    return result;
  });
}

async function measureBoards(root, observer, replay) {
  const profile = join(root, "service");
  const path = join(profile, "native.sqlite3");
  const board = new Board(join(root, "projects"));
  const model = new ReleaseModel([board]);
  return withLoopback(model, async (endpoint, check) => {
    await initialize(profile, endpoint, 5);
    let hostDigest,
      previous,
      epoch,
      expected = 0;
    const samples = [];
    for (const phase of [0, 1]) {
      const start = replay.boards;
      const host = join(root, "host-" + phase);
      const settings = await paired(
        profile,
        host,
        observer,
        async (client, service, snapshot) => {
          const digest = createHash("sha256")
            .update(readFileSync(join(host, "browser.cjs")))
            .digest("hex");
          hostDigest ??= digest;
          assert.equal(digest, hostDigest, "Browser changed during the replay");
          if (!phase) {
            await board.register(client);
            epoch = await client.enable(5);
          } else {
            await verifyRestart(
              previous,
              model,
              () => submit(client, board, epoch, start - 1),
              () => objective(client, previous),
            );
            console.log(JSON.stringify({ restart: start, new_requests: 0 }));
          }
          await diagnose(path, async (db) => {
            await replay.phase(
              phase,
              async (cycle) => {
                assert.equal(model.count, expected);
                const { id, info } = await completeBoard(path, db, client, board, epoch, cycle, check);
                previous = id;
                const requests = 41 + Number(cycle % 3 === 1);
                expected += requests;
                assert.equal(model.count, expected);
                const sample = await counters(service, snapshot);
                console.log(JSON.stringify({ cycle, sample, requests }));
                return { info, sample };
              },
              () => assert.equal(model.count, expected, "Idle replay made an unexpected request"),
            );
          });
          await sleep(2000);
          assert.equal(model.count, expected);
          return { idle: phase, sample: await counters(service, snapshot) };
        },
        { observe: true },
      );
      integrity(path, 10 * replay.boards);
      assert.equal(model.count, expected);
      samples.push(settings);
    }
    assert.equal(model.count, 41 * replay.boards + board.rateLimits);
    return { verified: 10 * replay.boards, model_requests: model.count, rate_limits: board.rateLimits, samples };
  });
}

export async function screenshots(root, observer) {
  const profile = join(root, "service");
  const board = new Board(join(root, "projects"), 1);
  const model = new ReleaseModel([board], { screenshot: true });
  return withLoopback(model, async (endpoint, check) => {
    await initialize(profile, endpoint, 5);
    const result = await paired(profile, join(root, "host"), observer, async (client) => {
      await board.register(client);
      const epoch = await client.enable(5);
      const { objective_id: id } = await submit(client, board, epoch, 0);
      const signal = AbortSignal.timeout(25_000);
      while (true) {
        check();
        if ((await objective(client, id, signal)).closure === "completed") break;
        await sleep(100, null, { signal });
      }
      const task = exactlyOne(await client.tasks(id), "work item");
      const detail = await client.get(coordinator + "/tasks/" + task.id);
      assert.equal(detail.closure, "completed");
      const report = detail.browser_report;
      assert.equal(report.process_id, board.browserProcess);
      const path = "/processes/" + report.process_id + "/browser-screenshots?";
      const query = {
        run_id: report.run_id,
        generation: report.generation,
        session_id: detail.session_id,
        report_id: report.report_artifact_id,
      };
      const response = await client.fetch(path + new URLSearchParams(query));
      assert.equal(response.headers.get("cache-control"), "no-store");
      const image = exactlyOne((await response.json()).items, "screenshot");
      const source = await client.get("/artifacts/" + query.report_id + "/content");
      const step = source.steps[image.step];
      assert.equal(step.tool, "browser_take_screenshot");
      assert.equal(step.status, "success");
      assert.ok(step.artifacts.some((blob) => blob.artifact_id === image.artifact_id));
      assert.equal(image.media_type, "image/png");
      const bytes = await (await client.fetch("/artifacts/" + image.artifact_id + "/content")).arrayBuffer();
      assert.ok(Buffer.from(bytes).subarray(0, 8).equals(Buffer.from("89504e470d0a1a0a", "hex")));
      assert.equal(image.digest, "sha256:" + createHash("sha256").update(Buffer.from(bytes)).digest("hex"));
      for (const key of Object.keys(query)) {
        const other = { ...query, [key]: key === "generation" ? 2 : "unrelated" };
        const denied = await client.fetch(path + new URLSearchParams(other), { status: 404 });
        await denied.body?.cancel();
      }
      return { verified: 1, model_requests: model.count };
    });
    integrity(join(profile, "native.sqlite3"), 1);
    assert.equal(model.count, 5);
    return result;
  });
}
