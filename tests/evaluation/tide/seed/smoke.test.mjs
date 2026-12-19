import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { embark, restore, sail, undo } from "./voyage.mjs";

const charts = JSON.parse(readFileSync(new URL("levels.json", import.meta.url)));

test("a trip begins at the chart's home port", () => {
  for (const [i, chart] of charts.entries()) {
    const { x, y, tide, steps } = embark(i, charts).turn;
    assert.equal(chart.map[y][x], "H");
    assert.equal(tide, chart.initialTide);
    assert.equal(steps, 0);
  }
});

test("one open-water move can be undone", () => {
  const game = embark(0, charts);
  const [next] = sail(game, "S", charts[0]);
  assert.equal(next.turn.y, 1);
  assert.equal(next.turn.steps, 1);
  assert.equal(next.turn.tide, "high");
  assert.deepEqual(undo(next), game);
});

test("a saved live trip reopens at the same position", () => {
  const [game] = sail(embark(1, charts), "S", charts[1]);
  assert.deepEqual(restore(JSON.stringify(game), charts), game);
});
