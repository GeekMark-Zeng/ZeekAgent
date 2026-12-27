import test from "node:test";
import assert from "node:assert/strict";
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { analyze, evidenceSet, referenceFacts } from "./council-inputs.mjs";
import { temporary } from "./lab.mjs";

test("a signed council accepts only its pinned report before opening any input directory", async () => {
  await temporary((root) => {
    const report = join(root, "report.md");
    writeFileSync(report, Buffer.alloc(21025));
    assert.throws(() => evidenceSet(report, join(root, "missing")), /report digest/);
  });
});
test("the release decision reads all nineteen documents and catches a swapped candidate", () => {
  const all = referenceFacts();
  assert.equal(
    Object.values(all).reduce((n, subject) => n + Object.keys(subject).length, 0),
    19,
  );
  for (const [name, pages] of Object.entries(all)) assert.ok(analyze(name, pages).length > 36);
  assert.match(analyze("Data", all.Data), /by 900 cents/);
  assert.throws(() => analyze("Data", { ...all.Data, "candidate.csv": all.Data["baseline.csv"] }));
});
test("unproved restore and retention hazards remain blockers", () => {
  const { Restore, Retention } = referenceFacts();
  assert.match(analyze("Restore", Restore), /2 records, expected 3/);
  assert.match(analyze("Retention", Retention), /H-45 is on legal hold/);
  assert.throws(() => analyze("Restore", { ...Restore, "orders.json": "[1,2,3]" }));
  assert.throws(() => analyze("Retention", { ...Retention, "cleanup.txt": "days=7; honor legal hold" }));
});
