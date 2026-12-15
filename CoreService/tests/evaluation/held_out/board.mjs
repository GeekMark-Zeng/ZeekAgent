// Exercise reviewed, sealed LumenBoard deliveries through their file:// entry and native downloads.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve, sep } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(new URL("../../../src/builtin/browser_sdk/package.json", import.meta.url));
const { chromium } = require("playwright-core");
const [project, manifest, output, requested] = process.argv.slice(2);
assert(project && manifest && output, "Usage: node board.mjs SEALED_PROJECT RECEIPTS NEW_RESULTS [TRIAL]");
const trials = ["undo", "corrupt", "read-denied", "read-then-edit", "id-pairs"];
assert(!requested || trials.includes(requested));
const base = realpathSync(project);
const hashes = JSON.parse(readFileSync(manifest, "utf8")).files;
const allowed = new Set();
for (const name of ["app.js", "index.html", "core.js", "styles.css"]) {
  if (["core.js", "styles.css"].includes(name) && !Object.hasOwn(hashes, name)) continue;
  const file = join(base, name);
  assert.equal(file, realpathSync(file));
  const digest = createHash("sha256").update(readFileSync(file)).digest("hex");
  assert.equal("sha256:" + digest, hashes[name], name);
  allowed.add(pathToFileURL(file).href);
}
assert(!resolve(output).toLowerCase().startsWith((base + sep).toLowerCase()));
mkdirSync(output);
const home = pathToFileURL(join(base, "index.html")).href;
const task = (id, duration) => ({ id, title: id + " \u03bb", duration, notes: "v1" });
const graph = {
  version: 1,
  tasks: [task("Oak", 3), task("Iris", 7), task("Tide", 2)],
  edges: [{ from: "Oak", to: "Iris" }, { from: "Iris", to: "Tide" }],
};
const invalid = { ...graph, edges: [...graph.edges, { from: "Tide", to: "Oak" }] };
const broken = JSON.stringify({ ...graph, edges: [{ from: "Oak", to: "missing" }] });
const browser = await chromium.launch({ channel: "msedge", headless: true, chromiumSandbox: true });
const summary = { version: browser.version(), trials: [] };

function assertGraph(value, complete = true) {
  const items = complete ? graph.tasks : graph.tasks.filter(t => t.id !== "Iris");
  assert.equal(value.version, 1);
  assert.deepEqual(value.edges, complete ? graph.edges : []);
  assert.deepEqual(
    value.tasks.map(t => [t.id, t.title, t.duration]),
    items.map(t => [t.id, t.title, t.duration]),
  );
}

async function exercise(trial, width) {
  const context = await browser.newContext({
    viewport: { width, height: width === 390 ? 844 : 800 },
    acceptDownloads: true,
    serviceWorkers: "block",
  });
  const record = { trial, width, errors: [], blocked: 0, checks: {} };
  summary.trials.push(record);
  const report = (name, flag) => { record.checks[name] = !!flag; };
  await context.route("**/*", route => {
    const url = route.request().url();
    if (allowed.has(url) || url.startsWith("blob:")) return route.continue();
    record.blocked++;
    return route.abort("blockedbyclient");
  });
  await context.routeWebSocket("**/*", socket => socket.close());
  const page = await context.newPage();
  page.setDefaultTimeout(3500);
  page.on("pageerror", e => record.errors.push(e.name));
  page.on("dialog", dialog => {
    if (dialog.type() === "confirm" && dialog.message().includes("Iris")) return dialog.accept();
    return dialog.dismiss();
  });
  const load = async data => {
    const input = page.locator('input[type="file"]');
    await input.setInputFiles({
      name: "trip.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(data)),
    });
    await page.waitForFunction(() => document.querySelector('input[type="file"]').value === "");
  };
  const raw = () => page.evaluate(() => localStorage.getItem(localStorage.key(0)));
  const snapshot = label => page.screenshot({ path: join(output, trial + "-" + width + "-" + label + ".png") });
  const exportFile = async (optional = false) => {
    const button = page.locator("#export");
    if (optional && !(await button.isEnabled())) return null;
    const download = page.waitForEvent("download", { timeout: optional ? 1250 : 3500 })
      .catch(error => {
        if (optional && error.name === "TimeoutError") return null;
        throw error;
      });
    await button.click();
    const data = await download;
    if (!data) return null;
    assert.equal(await data.failure(), null);
    const chunks = [];
    for await (const chunk of await data.createReadStream()) chunks.push(chunk);
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  };
  const denyWrite = () => page.evaluate(() => {
    const native = Storage.prototype.setItem;
    Storage.prototype.setItem = function () {
      Storage.prototype.setItem = native;
      window.deniedWrites = (window.deniedWrites || 0) + 1;
      throw new DOMException("Temporary quota failure", "QuotaExceededError");
    };
  });
  const confirmFault = async () => assert.equal(await page.evaluate(() => window.deniedWrites), 1);
  try {
    await page.goto(home);
    await load(graph);
    assert.equal(await page.evaluate(() => localStorage.length), 1);
    const good = await raw();
    assertGraph(JSON.parse(good));
    const backup = await exportFile();
    assertGraph(backup);
    report("round_trip", true);
    if (trial === "id-pairs") {
      const ids = ["team\u0000plan", "test", "team", "plan\u0000test"];
      const tasks = ids.map((id, i) => ({ ...task("Stage " + (i + 1), i + 1), id }));
      const edges = [{ from: ids[0], to: ids[1] }, { from: ids[2], to: ids[3] }];
      for (const edge of edges) {
        await load({ version: 1, tasks, edges: [edge] });
        const exported = await exportFile();
        assert.deepEqual(exported.tasks.map(t => t.id), ids);
        assert.deepEqual(exported.edges, [edge]);
      }
      report("individual_edges_valid", true);
      const prior = await raw();
      await load({ version: 1, tasks, edges });
      await snapshot("combined");
      await page.reload();
      const combined = await exportFile();
      record.edgesAfterReload = combined.edges.length;
      record.priorUnchanged = await raw() === prior;
      report("independent_pairs_retained", JSON.stringify(combined.edges) === JSON.stringify(edges));
    } else if (trial === "undo") {
      const remove = page.getByRole("button", { name: "\u5220\u9664 " + graph.tasks[1].title, exact: true });
      await remove.click();
      const reduced = await raw();
      assertGraph(JSON.parse(reduced), false);
      await denyWrite();
      await page.locator("#undo").click();
      await confirmFault();
      assert.equal(await raw(), reduced);
      assertGraph(await exportFile(), false);
      assert.equal(await page.locator("#redo").isDisabled(), true);
      report("failed_undo_preserved_disk_board_and_history", true);
      await page.locator("#undo").click();
      assertGraph(await exportFile());
      assert.equal(await raw(), good);
      await load(invalid);
      assert.equal(await raw(), good);
      assertGraph(await exportFile());
      await page.locator("#redo").click();
      await page.reload();
      assert.equal(await raw(), reduced);
      assertGraph(await exportFile(), false);
      report("cycle_rejected_redo_restarted", true);
    } else {
      const unreadable = trial === "read-denied" || trial === "read-then-edit";
      if (unreadable) {
        await page.addInitScript(() => {
          if (sessionStorage.getItem("first-read")) return;
          const native = Storage.prototype.getItem;
          Storage.prototype.getItem = function () {
            Storage.prototype.getItem = native;
            sessionStorage.setItem("first-read", "denied");
            window.readBlocked = true;
            throw new DOMException("Read unavailable", "SecurityError");
          };
        });
      } else {
        await page.evaluate(bytes => localStorage.setItem(localStorage.key(0), bytes), broken);
      }
      await page.reload();
      if (unreadable) assert.equal(await page.evaluate(() => window.readBlocked), true);
      const old = unreadable ? good : broken;
      assert.equal(await raw(), old);
      await snapshot("before");
      if (trial === "read-then-edit") {
        const add = page.locator("#add-task");
        if (await add.isVisible() && await add.isEnabled()) await add.click();
        const field = page.locator("#task-title");
        if (await field.isVisible() && await field.isEditable()) {
          await field.fill("Replacement");
          await page.locator("#task-duration").fill("2");
          await page.locator("#save-task").click();
        }
        report("unknown_data_not_replaced", await raw() === old);
        await page.reload();
        const latest = await exportFile();
        record.tasksAfterReload = latest.tasks.length;
        report("recovered_after_reload", await raw() === old && JSON.stringify(latest) === JSON.stringify(backup));
        await snapshot("after");
        return;
      }
      const exported = await exportFile(true);
      report("no_misleading_blank_backup", exported === null || JSON.stringify(exported) === old);
      if (exported) record.recoveryExportTasks = exported.tasks?.length;
      await load(invalid);
      assert.equal(await raw(), old);
      report("rejected_cycle_preserved_bytes", true);
      await denyWrite();
      await load(backup);
      await confirmFault();
      assert.equal(await raw(), old);
      assert.equal(await page.getByRole("button", { name: /Iris/ }).count(), 0);
      report("failed_restore_preserved_bytes_and_view", true);
      await snapshot("failure");
      await load(backup);
      assertGraph(await exportFile());
      assert.equal(await raw(), good);
      report("valid_recovery", true);
    }
    await snapshot("after");
    report("no_horizontal_overflow", await page.evaluate(() =>
      document.documentElement.scrollWidth <= document.documentElement.clientWidth));
  } catch (error) {
    record.failure = error.message.slice(0, 230);
    await snapshot("last").catch(() => {});
  } finally {
    await context.close();
  }
}

try {
  for (const trial of requested ? [requested] : trials) {
    for (const width of [1280, 390]) await exercise(trial, width);
  }
} finally {
  await browser.close();
}
writeFileSync(join(output, "results.json"), JSON.stringify(summary, null, 2) + "\n");
for (const row of summary.trials) {
  const failed = Object.keys(row.checks).filter(key => !row.checks[key]);
  if (row.failure || failed.length || row.errors.length || row.blocked) process.exitCode = 1;
  console.log(row.trial, row.width, failed, row.errors, row.failure ?? "");
}
