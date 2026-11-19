import assert from "node:assert/strict";
import test from "node:test";
import { CAPACITY, chatEntries, coordinate, counts, initialGoal, newGoal } from "../src/coordination.mjs";

function updateGoal(goal, action) {
  return coordinate([goal], goal.id, action)[0];
}

test("all objectives share the five slots and a second waiting objective gets the next turn", () => {
  let goals = [initialGoal(), newGoal("second")];
  goals = coordinate(goals, "second", { type: "send", id: "docs", text: "Check examples" });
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

test("a new objective requires an explicit recipient and a targeted update changes only that workspace", () => {
  const empty = newGoal("second");
  assert.equal(updateGoal(empty, { type: "send", text: "Check the release" }), empty);
  const assigned = updateGoal(empty, { type: "send", id: "orders", text: "Verify order totals" });
  assert.equal(assigned.tasks.length, 1);
  assert.equal(assigned.tasks[0].custom, "Verify order totals");
  const old = initialGoal();
  const changed = updateGoal(old, { type: "send", id: "gateway", text: "Include refunds" });
  assert.equal(changed.tasks.find((t) => t.id === "gateway").custom, "Include refunds");
  assert.ok(changed.tasks.filter((t) => t.id !== "gateway").every((t) => t.custom === undefined));
});
