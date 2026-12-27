// Small protocol fixtures with local, independently executable assertions.
// The commands test their own inputs. No external model or report is involved.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

function tests(program, entries) {
  return (
    [
      'const test = require("node:test"), assert = require("node:assert/strict");',
      'const run = require("../' + program + '");',
      ...entries.map(([name, statement]) => "test(" + JSON.stringify(name) + ", () => { " + statement + "; });"),
    ].join("\n") + "\n"
  );
}
const source = (fn) => "module.exports = " + fn.toString().replaceAll("\r\n", "\n") + ";\n";

function planner(items) {
  const done = new Map(),
    queue = [...items];
  if (new Set(queue.map((item) => item.id)).size !== queue.length) throw new Error("duplicate");
  let day = 0;
  while (queue.length) {
    const next = queue
      .filter((item) => (item.depends ?? []).every((id) => done.has(id)))
      .sort((a, b) => a.id.localeCompare(b.id))[0];
    if (!next) throw new Error("unavailable");
    if (!Number.isInteger(next.duration) || next.duration < 1) throw new Error("duration");
    done.set(next.id, day);
    day += next.duration;
    queue.splice(queue.indexOf(next), 1);
  }
  return Object.fromEntries(done);
}

// Reopen each immutable database image. A failed batch must leave the live
// connection unchanged, not just preserve an old copy held by the caller.
function journal(before) {
  const { DatabaseSync } = require("node:sqlite");
  const db = new DatabaseSync(":memory:");
  if (before) db.deserialize(before);
  db.exec("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, source TEXT, dest TEXT, amount INTEGER NOT NULL)");
  const seen = db.prepare("SELECT source,dest,amount FROM events WHERE id=?");
  const append = db.prepare("INSERT INTO events VALUES(?,?,?,?)");
  function balance(account) {
    return db
      .prepare(
        "SELECT COALESCE(SUM(CASE WHEN dest=? THEN amount WHEN source=? THEN -amount ELSE 0 END),0) AS v FROM events",
      )
      .get(account, account).v;
  }
  function post(...batch) {
    db.exec("BEGIN IMMEDIATE");
    try {
      for (const [id, amount, dest, source = null] of batch) {
        if (!Number.isSafeInteger(amount) || amount < 1 || !id || typeof id !== "string") throw new Error("invalid");
        if (!dest || typeof dest !== "string" || source === dest || (source !== null && typeof source !== "string"))
          throw new Error("invalid link");
        const old = seen.get(id);
        if (old) {
          if (old.source !== source || old.dest !== dest || old.amount !== amount) throw new Error("conflict");
          continue;
        }
        if (source !== null && balance(source) < amount) throw new Error("overdraft");
        if (!Number.isSafeInteger(balance(dest) + amount)) throw new Error("overflow");
        append.run(id, source, dest, amount);
      }
      db.exec("COMMIT");
    } catch (error) {
      db.exec("ROLLBACK");
      throw error;
    }
  }
  return { post, balance, save: () => db.serialize(), close: () => db.close() };
}

function ledgerChecks(cases) {
  return tests(
    "journal.js",
    cases.map(([name, statement]) => [
      name,
      [
        'const db=run(), receipt=["order",4,"A"], transfer=["move",1,"B","A"];',
        "let copy; try {",
        statement,
        "} finally { copy?.close(); db.close(); }",
      ].join("\n"),
    ]),
  );
}

function metrics(events) {
  const byMinute = new Map(),
    ids = new Set();
  for (const { id, second, value } of events) {
    if (!["string", "number"].includes(typeof id) || !Number.isInteger(second) || !Number.isFinite(value)) {
      throw new Error("invalid event");
    }
    if (ids.has(id)) continue;
    ids.add(id);
    const key = Math.floor(second / 60);
    byMinute.set(key, (byMinute.get(key) ?? 0) + value);
  }
  return Object.fromEntries(byMinute);
}

function query(samples, key, value) {
  if (!Array.isArray(samples) || typeof key !== "string" || !key.length) throw new Error("invalid query");
  return samples.filter(
    (item) => item !== null && typeof item === "object" && Object.hasOwn(item, key) && item[key] === value,
  );
}

function page() {
  const html = readFileSync(join(import.meta.dirname, "../browser/lumen-reference.html"), "utf8").replaceAll(
    "\r\n",
    "\n",
  );
  const parts = {};
  parts["index.html"] = html
    .replace(/<style>([\s\S]*?)<\/style>/, (_, css) => {
      parts["styles.css"] = css.trim() + "\n";
      return '<link rel="stylesheet" href="styles.css">';
    })
    .replace(/<script id="(core|app)">([\s\S]*?)<\/script>/g, (_, name, code) => {
      parts[name + ".js"] = code.trim() + "\n";
      return '<script src="' + name + '.js"></script>';
    });
  for (const key of ["styles.css", "core.js", "app.js"]) assert.ok(parts[key]);
  const graph = "tasks:[{id:1,days:2},{id:2,days:4}]";
  return {
    ...parts,
    "tests/core.test.js": tests("core.js", [
      ["empty graph", "assert.equal(run({tasks:[],edges:[]}),0)"],
      ["longest branch", "assert.equal(run({" + graph + ",edges:[]}),4)"],
      ["predecessor chain", "assert.equal(run({" + graph + ",edges:[{from:1,to:2}]}),6)"],
      [
        "reject cycle",
        [
          "const before={" + graph + ",edges:[{from:1,to:2}]};",
          "assert.throws(()=>run.modify(before,d=>d.edges.push({from:2,to:1})),/Cyclic/);",
          "assert.equal(run(before),6);",
          "const after=run.modify(before,d=>{d.tasks[1].days=5});",
          "assert.equal(run(JSON.parse(JSON.stringify(after))),7);",
          "assert.equal(run(before),6);",
        ].join("\n"),
      ],
    ]),
  };
}

export function referenceProjects() {
  const projects = {};
  function add(title, summary, expected, items) {
    const name = title + "-0001";
    const paths = Object.keys(items).filter((k) => k.startsWith("tests/"));
    const argv = ["--test", ...paths];
    const files = { "README.md": summary + "\n\nRun node " + argv.join(" ") + ".\n", ...items };
    projects[name] = { name, title, summary, expected, program: "node", argv, files, reference: true };
  }
  add("AtlasPlanner", "a deterministic single-resource queue", 5, {
    "planner.js": source(planner),
    "example.json": '[{"id":"B","duration":2},{"id":"A","duration":1}]\n',
    "tests/planner.test.js": tests("planner.js", [
      ["ready tasks", 'assert.deepEqual(run(require("../example.json")),{A:0,B:1})'],
      ["contention", 'assert.deepEqual(run([{id:"A",depends:["B"],duration:1},{id:"B",duration:2}]),{B:0,A:2})'],
      ["missing dependency", 'assert.throws(()=>run([{id:"A",depends:["x"]}]),/unavailable/)'],
      ["invalid days", 'assert.throws(()=>run([{id:"A",duration:0}]),/duration/)'],
      ["empty queue", "assert.deepEqual(run([]),{})"],
    ]),
  });
  add(
    "MosaicJournal",
    "a SQLite journal for transfers with atomic batches and reopening from a saved database image",
    8,
    {
      "journal.js": source(journal),
      "tests/journal.test.js": ledgerChecks([
        [
          "test_receipt_transfer_persistence_and_version_replay",
          [
            "db.post(receipt, transfer); copy=run(db.save()); copy.post(transfer);",
            'assert.equal(copy.balance("B"),1); assert.equal(copy.balance("A"),3);',
          ].join("\n"),
        ],
        [
          "test_valid_minimum_then_following_transfer_succeeds",
          [
            'db.post(["credit",1,"A"]); db.post(transfer); copy=run(db.save());',
            'assert.equal(copy.balance("A"),0); assert.equal(copy.balance("B"),1);',
          ].join("\n"),
        ],
        [
          "test_batch_atomicity_idempotency_and_payload_conflict",
          [
            'db.post(receipt,receipt); assert.equal(db.balance("A"),4);',
            'assert.throws(()=>db.post(transfer,["order",9,"A"]),/conflict/);',
            'assert.equal(db.balance("A"),4); assert.equal(db.balance("B"),0);',
          ].join("\n"),
        ],
        [
          "test_atomic_failure_then_valid_write_and_reopened_state",
          [
            'assert.throws(()=>db.post(receipt,["move",9,"B","A"]),/overdraft/);',
            'assert.equal(db.balance("A"),0); db.post(receipt, transfer); copy=run(db.save());',
            'assert.equal(copy.balance("A"),3); assert.equal(copy.balance("B"),1);',
          ].join("\n"),
        ],
      ]),
      "tests/types.test.js": ledgerChecks([
        [
          "test_json_input_preserves_numeric_primitive_types",
          [
            'const invalid=JSON.parse(\'["order","4","A"]\');',
            "assert.throws(()=>db.post(invalid),/invalid/); db.post(receipt, transfer);",
            'assert.equal(db.balance("A"),3);',
          ].join("\n"),
        ],
        ["invalid relationship", 'assert.throws(()=>db.post(["bad",1,"A","A"]),/invalid link/);'],
        ["minimum amount", 'assert.throws(()=>db.post(["bad",0,"A"]),/invalid/);'],
        [
          "aggregate overflow",
          [
            'db.post(["large",Number.MAX_SAFE_INTEGER,"A"]); assert.throws(()=>db.post(receipt),/overflow/);',
            'assert.equal(db.balance("A"),Number.MAX_SAFE_INTEGER);',
          ].join("\n"),
        ],
      ]),
    },
  );
  add("RillMetrics", "a minute aggregator with duplicate event handling and a fixed workload", 10, {
    "metrics.js": source(metrics),
    "benchmark.js": [
      'const run=require("./metrics.js"),assert=require("node:assert/strict");',
      "const rows=Array.from({length:50000},(_,id)=>({id,second:id,value:1}));",
      "const start=performance.now(), totals=run(rows);",
      "assert.equal(Object.values(totals).reduce((a,b)=>a+b,0),50000);",
      "console.log(JSON.stringify({events:rows.length,ms:performance.now()-start}));",
    ].join("\n"),
    "tests/metrics.test.js": tests("metrics.js", [
      ["empty stream", "assert.deepEqual(run([]),{})"],
      ["end boundary", "assert.deepEqual(run([{id:1,second:60,value:1}]),{1:1})"],
      ["before boundary", "assert.deepEqual(run([{id:1,second:59,value:1}]),{0:1})"],
      ["negative time", 'assert.deepEqual(run([{id:1,second:-1,value:1}]),{"-1":1})'],
      ["deduplicate", "assert.deepEqual(run([{id:1,second:30,value:1},{id:1,second:35,value:2}]),{0:1})"],
      ["minute sum", "assert.deepEqual(run([{id:1,second:0,value:1},{id:2,second:40,value:2}]),{0:3})"],
    ]),
    "tests/types.test.js": tests("metrics.js", [
      ["wrong id", "assert.throws(()=>run([{id:{},second:0,value:1}]),/invalid/)"],
      ["invalid time", "assert.throws(()=>run([{id:1,second:0.1,value:1}]),/invalid/)"],
      ["invalid primitive", "assert.throws(()=>run([{id:1,second:0,value:true}]),/invalid/)"],
      ["non finite value", "assert.throws(()=>run([{id:1,second:0,value:Infinity}]),/invalid/)"],
    ]),
  });
  add(
    "LumenBoard",
    "an offline HTML dependency board for desktop and narrow screens with keyboard controls " +
      "and saved backup recovery after corruption",
    4,
    page(),
  );
  add("QuillQuery", "an exact match query library with literal data", 10, {
    "query.js": source(query),
    "example.json": '[{"name":"Dock"},{"name":"Yard"}]\n',
    "tests/query.test.js": tests("query.js", [
      ["example", 'assert.deepEqual(run(require("../example.json"),"name","Dock"),[{name:"Dock"}])'],
      ["exact type", 'assert.deepEqual(run([{a:1}],"a","1"),[])'],
      ["empty input", 'assert.deepEqual(run([],"a",1),[])'],
      ["null row", 'assert.deepEqual(run([null,{a:1}],"a",1),[{a:1}])'],
      ["missing key", 'assert.deepEqual(run([{}],"a",undefined),[])'],
      ["invalid input", 'assert.throws(()=>run("bad","a",1),/invalid/)'],
    ]),
    "tests/literals.test.js": tests("query.js", [
      ["unnamed key", 'assert.throws(()=>run([],"",1),/invalid/)'],
      ["space", 'assert.equal(run([{a:" "}],"a"," ").length,1)'],
      ["line break", 'assert.equal(run([{a:"\\n"}],"a","\\n").length,1)'],
      ["literal punctuation", 'assert.equal(run([{a:"*"}],"a","*").length,1)'],
    ]),
  });
  const duties = Object.fromEntries(
    Object.values(projects).map((p) => [p.name, p.name + ": Build " + p.summary + " and run its automated tests."]),
  );
  const ending = "Finally report the workspace results.";
  const request = ["Dispatch one independent task per workspace.", ...Object.values(duties), ending].join("\n\n");
  return { request, duties, projects, ending, reference: true };
}
