import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import { eventTable } from "../../evals/scoring/stock-schema.mjs";

function inspect(schema, check) {
  const db = new DatabaseSync(":memory:");
  try {
    db.exec(schema);
    check(db);
  } finally {
    db.close();
  }
}

test("a sequence and one event payload select the log independently of the submitted table name", () => {
  inspect(`
    CREATE TABLE current(seq INTEGER, state TEXT);
    CREATE TABLE audit_log(seq INTEGER PRIMARY KEY, rid TEXT UNIQUE, request TEXT, result TEXT);
    CREATE VIEW events AS SELECT * FROM audit_log;
  `, db => assert.equal(eventTable(db), "audit_log"));
});

test("two candidate logs never lead to guessing the target of a fault injection", () => {
  inspect("CREATE TABLE events(seq, body); CREATE TABLE journal(seq, payload);", db => {
    assert.throws(() => eventTable(db), /one event log/);
  });
});

test("a submitted identifier cannot be interpolated into the probe SQL", () => {
  inspect('CREATE TABLE "quotes;--"(seq, body);', db => {
    assert.throws(() => eventTable(db), /identifier/);
  });
});
