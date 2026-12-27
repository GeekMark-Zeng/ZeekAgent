// Invoked by zeekagent-grade inside the disposable read-only sandbox.
// Do not import generated files in the evaluator process.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const load = (file) => import(pathToFileURL(resolve(file)));
const selected = process.argv[1];
switch (selected) {
  case "greeting":
    break;
  case "stable-unique": {
    const { stableUnique } = await load("unique.mjs");
    assert.deepEqual(stableUnique([3, 1, 3, 2]), [3, 1, 2]);
    assert.deepEqual(stableUnique(["b", "a", "b"].values()), ["b", "a"]);
    assert.deepEqual(stableUnique([]), []);
    assert.deepEqual(stableUnique([null, "a", 1, null]), [null, "a", 1]);
    break;
  }
  case "checkout": {
    const { lineTotal } = await load("pricing.mjs");
    const { total } = await load("checkout.mjs");
    assert.equal(lineTotal(17, 3), 51);
    assert.equal(
      total([
        [17, 3],
        [5, 2],
        [2, 0],
      ]),
      61,
    );
    assert.equal(total([]), 0);
    for (const invalid of [-1, true, "3", 1.5, null]) {
      assert.throws(() => lineTotal(invalid, 2));
      assert.throws(() => lineTotal(2, invalid));
      assert.throws(() => total([[2, invalid]]));
    }
    break;
  }
  case "api-alias": {
    const { normalizeRequest } = await load("api.mjs");
    assert.equal(normalizeRequest({}), 20);
    for (const key of ["page_size", "limit"]) {
      for (const n of [1, 7, 100]) assert.equal(normalizeRequest({ [key]: n }), n);
      for (const n of [0, 101, true, null, "3", 1.5]) assert.throws(() => normalizeRequest({ [key]: n }));
    }
    assert.throws(() => normalizeRequest({ page_size: 2, limit: 2 }));
    const docs = readFileSync("README.md", "utf8");
    assert.match(docs, /page_size/);
    assert.match(docs, /limit/);
    break;
  }
  case "migration": {
    const { DatabaseSync } = await import("node:sqlite");
    const { upgrade } = await load("migration.mjs");
    const initial = "CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT); PRAGMA user_version=1;";
    const db = new DatabaseSync(":memory:");
    db.exec(initial + "INSERT INTO users VALUES (7,'Ada'),(9,NULL);");
    const rows = () =>
      db
        .prepare("SELECT * FROM users ORDER BY id")
        .all()
        .map((row) => Object.values(row));
    upgrade(db);
    assert.equal(db.prepare("PRAGMA user_version").get().user_version, 2);
    assert.deepEqual(rows(), [
      [7, "Ada", "Ada"],
      [9, null, null],
    ]);
    db.exec("UPDATE users SET display_name='Custom' WHERE id=7");
    upgrade(db);
    assert.deepEqual(rows(), [
      [7, "Ada", "Custom"],
      [9, null, null],
    ]);
    db.close();
    const other = new DatabaseSync(":memory:");
    other.exec(
      initial +
        "INSERT INTO users VALUES (1,'Keep'); " +
        "CREATE TRIGGER reject_update BEFORE UPDATE ON users BEGIN SELECT RAISE(ABORT, 'injected failure'); END;",
    );
    assert.throws(() => upgrade(other), /injected failure/);
    assert.equal(other.prepare("PRAGMA user_version").get().user_version, 1);
    assert.equal(other.prepare("PRAGMA table_info(users)").all().length, 2);
    assert.deepEqual(Object.values(other.prepare("SELECT * FROM users").get()), [1, "Keep"]);
    assert.equal(other.isTransaction, false);
    other.close();
    break;
  }
  case "zero-average": {
    const { average } = await load("stats.mjs");
    assert.equal(average([null, 0, 4]), 2);
    assert.equal(average([0, 0]), 0);
    assert.equal(average([-2, 2, null]), 0);
    assert.throws(() => average([]));
    assert.throws(() => average([null, null]));
    break;
  }
  default:
    assert.fail("Invalid evaluation case");
}
for (const file of readdirSync(".")
  .filter((name) => name.endsWith(".test.mjs"))
  .sort()) {
  await load(file);
}
process.stdout.write("ZEEK_EVAL_COMPLETE\n");
