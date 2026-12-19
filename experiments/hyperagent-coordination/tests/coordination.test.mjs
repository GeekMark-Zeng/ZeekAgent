import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { CAPACITY, chatEntries, coordinate, counts, initialGoal, newGoal } from "../src/coordination.mjs";

const fixture = readFileSync(new URL("../content.zh.md", import.meta.url), "utf8");
const catalog = JSON.parse(fixture.match(/```json\s*([\s\S]*?)\s*```/)[1]);
const { samples } = catalog;
function updateGoal(goal, action) {
  return coordinate([goal], goal.id, action, catalog)[0];
}

test("all objectives share the five slots and a second waiting objective gets the next turn", () => {
  let goals = [initialGoal(), newGoal("second")];
  goals = coordinate(goals, "second", { type: "send", text: "Have developer-docs check examples" }, catalog);
  assert.equal(goals[1].tasks[0].status, "queued");
  goals = coordinate(goals, "release", { type: "advance" });
  assert.equal(goals[1].tasks[0].status, "running");
  assert.equal(
    goals.reduce((sum, goal) => sum + counts(goal.tasks).running, 0),
    CAPACITY,
  );
});

test("adjacent completion receipts share one chat summary while original events and decisions stay distinct", () => {
  let goal = updateGoal(initialGoal(), { type: "advance" });
  goal = updateGoal(goal, { type: "advance" });
  goal = updateGoal(goal, { type: "review", id: "audit", allow: false });
  goal = updateGoal(goal, { type: "advance" });
  const milestones = chatEntries(goal.messages).filter((entry) => entry.kind === "milestone");
  assert.equal(goal.messages.filter((entry) => entry.kind === "milestone").length, 3);
  assert.deepEqual(
    milestones.map((entry) => entry.finished),
    [["gateway", "merchant"], ["payments"]],
  );
});

test("a returned approval queues behind already eligible work", () => {
  const accepted = updateGoal(initialGoal(), { type: "review", id: "audit", allow: true });
  const advanced = updateGoal(accepted, { type: "advance" });
  assert.equal(advanced.tasks.find((task) => task.id === "mobile").status, "running");
  assert.equal(advanced.tasks.find((task) => task.id === "audit").status, "queued");
});

test("approval preserves the queue when full and every eligible workspace can ultimately finish", () => {
  let goal = initialGoal();
  assert.deepEqual(counts(goal.tasks), { running: 5, approval: 1, queued: 2, dependency: 1, blocked: 0, done: 1 });
  goal = updateGoal(goal, { type: "review", id: "audit", allow: true });
  assert.equal(goal.tasks.find((task) => task.id === "audit").status, "queued");
  assert.equal(updateGoal(goal, { type: "review", id: "audit", allow: true }), goal);
  while (goal.tasks.some((task) => task.status === "running")) {
    goal = updateGoal(goal, { type: "advance" });
    assert.ok(counts(goal.tasks).running <= CAPACITY);
    const joint = goal.tasks.find((task) => task.id === "joint");
    if (joint.status !== "dependency") {
      assert.ok(
        ["gateway", "payments"].every((id) => goal.tasks.find((task) => task.id === id).status === "done"),
      );
    }
  }
  assert.equal(counts(goal.tasks).done, 10);
  assert.equal(goal.messages.at(-1).complete, true);
});

test("pause stops refills, and a denied approval prevents global completion", () => {
  let goal = updateGoal(initialGoal(), { type: "pause" });
  goal = updateGoal(goal, { type: "advance" });
  assert.equal(counts(goal.tasks).running, 4);
  goal = updateGoal(goal, { type: "pause" });
  assert.equal(counts(goal.tasks).running, 5);
  goal = updateGoal(goal, { type: "review", id: "audit", allow: false });
  while (counts(goal.tasks).running) goal = updateGoal(goal, { type: "advance" });
  assert.equal(counts(goal.tasks).done, 9);
  assert.equal(counts(goal.tasks).blocked, 1);
  assert.equal(goal.messages.at(-1).complete, false);
});

test("a goal accepts ordinary text and a named follow-up changes only its resolved workspace", () => {
  const empty = newGoal("second");
  const unclear = updateGoal(empty, { type: "send", text: "Check the release" });
  assert.equal(unclear.tasks.length, 0);
  assert.equal(unclear.pendingInput.text, "Check the release");
  const assigned = updateGoal(empty, { type: "send", text: "Have order-service verify totals" });
  assert.equal(assigned.tasks.length, 1);
  assert.equal(assigned.tasks[0].id, "orders");
  assert.equal(assigned.tasks[0].original, "Have order-service verify totals");
  const old = initialGoal();
  const changed = updateGoal(old, { type: "send", id: "orders", text: "Ask api-gateway to include refunds" });
  assert.equal(changed.tasks.find((t) => t.id === "gateway").custom, "Ask api-gateway to include refunds");
  assert.ok(changed.tasks.filter((t) => t.id !== "gateway").every((t) => t.custom === undefined));
});

test("a clarification binds the original instruction once, after the user identifies a candidate in words", () => {
  let goal = updateGoal(newGoal("two"), { type: "send", text: samples.ambiguous });
  assert.deepEqual(goal.pendingInput.candidates, ["payments", "lab"]);
  assert.equal(goal.tasks.length, 0);
  goal = updateGoal(goal, { type: "send", text: samples.unclear });
  assert.equal(goal.tasks.length, 0);
  goal = updateGoal(goal, { type: "send", text: samples.askStatus });
  assert.equal(goal.pendingInput.text, samples.ambiguous);
  goal = updateGoal(goal, { type: "send", text: samples.main });
  assert.deepEqual(
    goal.tasks.map((t) => [t.id, t.original]),
    [["payments", samples.ambiguous]],
  );
  assert.equal(goal.pendingInput, null);
  assert.equal(goal.messages.filter((m) => m.kind === "user" && m.text === samples.ambiguous).length, 1);
});

test("explicit plural targets, one semantic candidate and objective-wide guidance remain distinct", () => {
  const assigned = updateGoal(newGoal("new"), { type: "send", text: samples.both });
  assert.deepEqual(
    assigned.tasks.map((t) => t.id),
    ["gateway", "payments"],
  );
  const noted = updateGoal(assigned, { type: "send", text: samples.scoped });
  assert.deepEqual(noted.tasks, assigned.tasks);
  assert.equal(noted.messages.at(-1).key, "scopeNote");
  const alone = updateGoal(newGoal("other"), { type: "send", text: catalog.directory.docs.hints[0] });
  assert.deepEqual(alone.pendingInput.candidates, ["docs"]);
  assert.equal(alone.tasks.length, 0);
});

test("a turn records its selected binding, workspaces keep their own model and forbidden routes wait for retry", () => {
  let goal = updateGoal(initialGoal(), {
    type: "send",
    text: "Ask api-gateway to check callbacks",
    model: "local/qwen",
  });
  goal = updateGoal(goal, { type: "send", text: "Ask api-gateway to repeat the check", model: "cloud/deepseek" });
  assert.deepEqual(
    goal.messages.filter((m) => m.kind === "sent").map((m) => m.modelRef),
    ["local/qwen", "cloud/deepseek"],
  );
  const task = goal.tasks.find((t) => t.id === "gateway");
  assert.equal(task.currentModel, catalog.models.workerDefault);
  const before = goal.tasks;
  goal = updateGoal(goal, { type: "send", text: samples.audit, model: "cloud/deepseek" });
  assert.deepEqual(goal.tasks, before);
  assert.equal(goal.messages.at(-1).key, "routeRestricted");
  const blocked = updateGoal(goal, { type: "retry", model: "missing/model" });
  assert.equal(blocked.messages.at(-1).key, "modelUnavailable");
  goal = updateGoal(blocked, { type: "retry", model: "default" });
  assert.equal(goal.pendingInput, null);
  assert.equal(goal.tasks.find((t) => t.id === "audit").custom, samples.audit);
  assert.equal(goal.messages.filter((m) => m.kind === "user" && m.text === samples.audit).length, 1);
});

test("an execution model request affects the named work item's next run and cannot approve a pending resource", () => {
  let goal = updateGoal(initialGoal(), { type: "send", text: samples.workerChange });
  const gateway = goal.tasks.find((t) => t.id === "gateway");
  assert.equal(gateway.currentModel, catalog.models.workerDefault);
  assert.equal(gateway.nextModel, "cloud/deepseek");
  assert.equal(gateway.permission, "readonly");
  assert.equal(goal.tasks.find((t) => t.id === "orders").nextModel, undefined);
  goal = updateGoal(goal, { type: "send", text: samples.grant });
  assert.equal(goal.tasks.find((t) => t.id === "audit").status, "approval");
  assert.equal(goal.messages.at(-1).key, "originalApproval");
});

test("a path must match a registered root and an either-or instruction never fans out", () => {
  const root = catalog.directory.payments.path;
  const exact = updateGoal(newGoal("path"), { type: "send", text: `Ask ${root.replaceAll("/", "\\")} to verify` });
  assert.deepEqual(
    exact.tasks.map((t) => t.id),
    ["payments"],
  );
  for (const text of [`Ask ${root}/copy to verify`, "Use api-gateway or payment-core"]) {
    assert.equal(updateGoal(newGoal("path"), { type: "send", text }).tasks.length, 0);
  }
});

test("an ambiguous member of a joint instruction is clarified without dropping the already named party", () => {
  const first = updateGoal(newGoal("joint"), { type: "send", text: catalog.samples.mixed });
  assert.equal(first.tasks.length, 0);
  assert.deepEqual(first.pendingInput.candidates, ["payments", "lab"]);
  const second = updateGoal(first, { type: "send", text: samples.main });
  assert.deepEqual(
    second.tasks.map((t) => t.id),
    ["gateway", "payments"],
  );
  const repeated = updateGoal(second, { type: "send", text: samples.main });
  assert.equal(repeated.messages.filter((m) => m.kind === "sent").length, 1);
});

test("two separate named instructions retain their own text when dispatched", () => {
  const goal = updateGoal(newGoal("separate"), { type: "send", text: catalog.samples.separate });
  assert.deepEqual(
    goal.tasks.map((task) => task.original),
    catalog.samples.separate.split(";"),
  );
});

test("an execution model request in one clause cannot change another recipient's configuration", () => {
  const goal = updateGoal(initialGoal(), { type: "send", text: catalog.samples.mixedSettings });
  assert.equal(goal.tasks.find((t) => t.id === "gateway").nextModel, "cloud/deepseek");
  assert.equal(goal.tasks.find((t) => t.id === "payments").nextModel, undefined);
  assert.equal(goal.tasks.find((t) => t.id === "payments").custom, catalog.samples.mixedSettings.split(";")[1]);
});

test("a new upstream instruction makes its previously completed integration dependent again", () => {
  let goal = updateGoal(initialGoal(), { type: "review", id: "audit", allow: true });
  while (counts(goal.tasks).running) goal = updateGoal(goal, { type: "advance" });
  goal = updateGoal(goal, { type: "send", text: "Ask api-gateway to verify a new callback" });
  assert.equal(goal.tasks.find((t) => t.id === "joint").status, "dependency");
  assert.equal(counts(goal.tasks).done, 8);
  goal = updateGoal(goal, { type: "advance" });
  assert.equal(goal.tasks.find((t) => t.id === "joint").status, "running");
});

test("a model preference alone starts no workspace run, while work and settings together reach the first run", () => {
  const empty = newGoal("configured");
  const settingsOnly = updateGoal(empty, { type: "send", text: samples.workerChange });
  assert.equal(settingsOnly.tasks.length, 0);
  const first = updateGoal(empty, { type: "send", text: samples.withSettings });
  assert.equal(first.tasks[0].currentModel, "cloud/deepseek");
  assert.equal(first.tasks[0].original, samples.withSettings);
  const revised = updateGoal(initialGoal(), { type: "send", text: samples.withSettings });
  assert.equal(revised.tasks.find((t) => t.id === "gateway").custom, samples.withSettings);
  assert.equal(revised.tasks.find((t) => t.id === "gateway").currentModel, catalog.models.workerDefault);
});

test("a workspace referenced as evidence is not a recipient and its route restriction still applies", () => {
  const empty = newGoal("privacy");
  const scoped = updateGoal(empty, { type: "send", text: samples.scopeReference });
  assert.equal(scoped.tasks.length, 0);
  const blocked = updateGoal(empty, { type: "send", text: samples.referenceOnly, model: "cloud/deepseek" });
  assert.equal(blocked.messages.at(-1).key, "routeRestricted");
  const routed = updateGoal(blocked, { type: "retry", model: "local/qwen" });
  assert.deepEqual(
    routed.tasks.map((task) => task.id),
    ["gateway"],
  );
});

test("a bare confirmation resolves exactly one semantic candidate and cannot pick between two", () => {
  let goal = updateGoal(newGoal("one"), { type: "send", text: catalog.directory.docs.hints[0] });
  goal = updateGoal(goal, { type: "send", text: catalog.language.yes[1] });
  assert.deepEqual(
    goal.tasks.map((task) => task.id),
    ["docs"],
  );
  const ambiguous = updateGoal(newGoal("two"), { type: "send", text: samples.ambiguous });
  assert.equal(updateGoal(ambiguous, { type: "send", text: catalog.language.yes[1] }).tasks.length, 0);
});
