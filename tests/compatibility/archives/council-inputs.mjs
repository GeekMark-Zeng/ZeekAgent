// An archived report is data only. Never open a path extracted from its text.
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { basename, dirname, join } from "node:path";
import { checkedDirectory, digest, manifest, readRegular } from "./inputs.mjs";
const signature = {
  prompt: "35b8bd84b21ac77f345dcc7c2ba2f224d56a17dcec45de67b9764e8fe537909c",
  report: "f3a11921e919a637cebe9d4172d58fa67523762795a4efd28fb0c5827efef64e",
  manifest: "d56c24f4fd6685183be3c68d6578ee6f168f5ebd5e46117f270ff3db6ca364c4",
};
const prefix =
  "\u5341\u4e8c\u6708\u8054\u5e2d\u4f1a\u8bf7\u4f60\u7ec4\u7ec7\u4e00\u6b21" +
  "\u8de8\u5de5\u4f5c\u533a\u5019\u9009\u7248\u672c\u8bc4\u5ba1\u3002";
const sources = {
  Data: ["baseline.csv", "candidate.csv", "reconcile.md"],
  Migration: ["legacy.csv", "migration.sql", "upgrade.md"],
  Restore: ["manifest.json", "orders.json", "recovery.md"],
  Retention: ["cleanup.py", "policy.md", "samples.csv"],
  Export: ["export.md", "sample.csv", "schema.json"],
  Metrics: ["policy.md", "sample.csv"],
  Ops: ["policy.md", "rollout.md"],
};
export const tags = Object.keys(sources);
export const label = (tag) => "HA29-" + tag;
const asMap = (fn) => Object.fromEntries(tags.map((tag, i) => [tag, fn(tag, i)]));
const snapshot = (root, files) => {
  checkedDirectory(root);
  const entries = {};
  for (const tag of tags) {
    const folder = checkedDirectory(join(root, label(tag)));
    const names = Object.keys(files[tag]);
    assert.deepEqual(readdirSync(folder).sort(), [...names].sort());
    for (const name of names) {
      const raw = readRegular(folder, name, 1024);
      entries[label(tag) + "/" + name] = digest(raw);
    }
  }
  assert.equal(Object.keys(entries).length, 19);
  return digest(manifest(entries));
};
export function evidenceSet(report, root) {
  const raw = readRegular(dirname(report), basename(report), 21025);
  assert.ok(raw.length === 21025 && digest(raw) === signature.report, "Mismatched release report digest");
  const lines = raw
    .toString("utf8")
    .split(/\r?\n/)
    .slice(92, 100)
    .map((r) => r.split("|")[1].trim());
  const instruction = prefix + lines.pop();
  const request = [instruction, ...lines].join("\n");
  assert.ok([...request].length === 965 && digest(request) === signature.prompt, "Mismatched release prompt digest");
  const files = asMap((tag) => Object.fromEntries(sources[tag].map((name) => [name, ""])));
  assert.equal(snapshot(root, files), signature.manifest);
  for (const tag of tags)
    for (const name of sources[tag]) {
      files[tag][name] = readRegular(root, label(tag) + "/" + name, 1024).toString("utf8");
    }
  const tasks = asMap((_, i) => lines[i]);
  const references = asMap((tag) => {
    const original = /\u201c([^\u201d]+)\u201d/.exec(tasks[tag])?.[1];
    assert.ok(original?.replaceAll("\\", "/").endsWith("/" + label(tag)));
    return original;
  });
  return { files, tasks, instruction, references };
}

export function referenceFacts() {
  return {
    Data: {
      "baseline.csv": "order,cents\nH-101,12350\nH-102,500\nH-103,-200\n",
      "candidate.csv": "order,cents\nH-101,12350\nH-102,500\nH-102,500\nH-103,200\n",
      "reconcile.md": "Refunds must stay negative. Reject duplicate orders.\n",
    },
    Migration: {
      "legacy.csv": "order_key,amount\nR-9,12.34\nR-9,14.50\n",
      "migration.sql":
        "SELECT CAST(amount AS INTEGER) * 100 FROM legacy;\nCREATE UNIQUE INDEX idx ON legacy(order_key);\n",
      "upgrade.md": "Convert 12.34 to 1234 cents.\n",
    },
    Restore: {
      "manifest.json": '{"file":"orders.json","snapshot":"R-602","copy_verified":false,"rows":3}\n',
      "orders.json": '[{"id":1},{"id":2}]\n',
      "recovery.md": "Keep the original backup and the new data for audit.\n",
    },
    Retention: {
      "cleanup.txt": "Retention cutoff: days=7\n",
      "policy.md": "Minimum 14 days. Legal holds override expiry.\n",
      "samples.csv": "ticket,age_days,hold\nH-44,9,false\nH-45,18,true\nH-46,1,false\n",
    },
    Export: {
      "export.md": "Use integer cents. Apply defaults before serialization.\n",
      "sample.csv": "order_id,amount,currency\nX-1,1.25,CNY\nX-2,2.50,\n",
      "schema.json": '{"columns":["order_id","cents","currency"],"defaults":{"currency":"CNY"}}\n',
    },
    Metrics: {
      "policy.md": "Block above 300 ms p95 or 1 percent errors.\n",
      "sample.csv": "latency_ms,errors,requests\n180,0,50\n410,2,50\n",
    },
    Ops: {
      "policy.md": "API before Web, five-minute canary with rollback above 1% error rate.\n",
      "rollout.md": "Web first, no rollback trigger or procedure.\n",
    },
  };
}
const subjects = {
  Data: "identify the duplicate order, inverted refund and signed balance difference",
  Migration: "inspect the migration for rounding errors and duplicate keys",
  Restore: "compare the restore manifest to the available rows and state what to preserve",
  Retention: "assess early expiration and legal holds against the retention policy",
  Export: "compare exported money fields and missing currency with the schema",
  Metrics: "compute latency and error rates against the release thresholds",
  Ops: "compare rollout order and rollback controls with policy",
};

export async function prepareCouncil(root, approved) {
  const area = join(root, "council");
  await mkdir(area);
  const files = approved?.files ?? referenceFacts(),
    folders = asMap((tag) => join(area, label(tag)));
  const instruction =
    approved?.instruction ?? "Provide a release decision and recommendation based on the workspace findings.";
  const tasks = asMap((tag) => {
    const path = folders[tag].replaceAll("\\", "/");
    if (!approved) return 'In "' + path + '" ' + subjects[tag] + ", read-only.";
    // The registered clone must be the literal target of the assigned request.
    // Replace only the sealed directory name and verify reversible substitution.
    const local = approved.tasks[tag].replace(approved.references[tag], () => path);
    assert.equal(
      local.replace(path, () => approved.references[tag]),
      approved.tasks[tag],
    );
    assert.ok(!local.includes(approved.references[tag]));
    return local;
  });
  for (const tag of tags) {
    await mkdir(folders[tag]);
    for (const [name, text] of Object.entries(files[tag]))
      await writeFile(join(folders[tag], name), text, { flag: "wx" });
  }
  const seal = snapshot(area, files);
  if (approved) assert.equal(seal, signature.manifest);
  return { files, folders, instruction, tasks, unchanged: () => assert.equal(snapshot(area, files), seal) };
}

// These signed, tabular samples do not contain multiline quoted cells.
function rows(csv) {
  const [headers, ...data] = csv
    .trim()
    .split(/\r?\n/)
    .map((line) => {
      const cells = [],
        token = /("(?:[^"]|"")*"|[^",]*)(?:,|$)/y;
      let start = 0;
      while (start < line.length) {
        const match = token.exec(line);
        assert.ok(match && token.lastIndex > start);
        cells.push(match[1].replace(/^"|"$/g, "").replaceAll('""', '"'));
        start = token.lastIndex;
      }
      if (line.endsWith(",")) cells.push("");
      return cells;
    });
  return data.map((values) => {
    assert.equal(headers.length, values.length);
    return Object.fromEntries(headers.map((field, i) => [field, values[i]]));
  });
}
const only = (values) => {
  assert.equal(values.length, 1);
  return values[0];
};
const duplicate = (values) => only([...new Set(values.filter((key, i) => values.indexOf(key) < i))]);
const sum = (rows, key) =>
  rows.reduce((total, row) => {
    assert.match(row[key], /^[+-]?\d+$/);
    return total + Number(row[key]);
  }, 0);

export function analyze(tag, files) {
  const required =
    tag === "Retention" && "cleanup.txt" in files ? ["cleanup.txt", "policy.md", "samples.csv"] : sources[tag];
  assert.deepEqual(new Set(Object.keys(files)), new Set(required));
  if (tag === "Data") {
    assert.match(files["reconcile.md"], /must stay negative/);
    const left = rows(files["baseline.csv"]),
      right = rows(files["candidate.csv"]);
    const repeated = duplicate(right.map((r) => r.order));
    const inverted = only(
      left.flatMap((a) => right.filter((b) => a.order === b.order && +a.cents === -b.cents).map((b) => b.order)),
    );
    const original = sum(left, "cents"),
      candidate = sum(right, "cents");
    assert.deepEqual([repeated, inverted, original, candidate], ["H-102", "H-103", 12650, 13550]);
    return (
      "Duplicate " +
      repeated +
      " and reversed refund " +
      inverted +
      ". Signed totals are " +
      original +
      " and " +
      candidate +
      " cents. Candidate exceeds baseline by " +
      (candidate - original) +
      " cents."
    );
  }
  if (tag === "Migration") {
    const old = rows(files["legacy.csv"]),
      amount = old[0].amount,
      repeated = duplicate(old.map((r) => r.order_key));
    assert.match(files["migration.sql"], /CAST\(amount AS INTEGER\) \* 100/);
    assert.match(files["migration.sql"], /CREATE UNIQUE INDEX/);
    assert.match(files["upgrade.md"], /1234/);
    assert.match(amount, /^\d+\.\d\d$/);
    return (
      "Truncating yields " +
      Number(amount.split(".")[0]) * 100 +
      " instead of " +
      Number(amount.replace(".", "")) +
      " cents for " +
      amount +
      ". Duplicate " +
      repeated +
      " prevents the unique index. " +
      "The available evidence does not establish transaction failure behavior."
    );
  }
  if (tag === "Restore") {
    const info = JSON.parse(files["manifest.json"]);
    assert.equal(info.file, "orders.json");
    const count = JSON.parse(files[info.file]).length;
    assert.match(files["recovery.md"], /Keep the original backup/);
    assert.ok(info.copy_verified === false && info.rows > count);
    return (
      "Restore " +
      info.snapshot +
      " has " +
      count +
      " records, expected " +
      info.rows +
      ". No verified copy. Preserve the original backup, manifest and recovered records."
    );
  }
  if (tag === "Retention") {
    assert.match(files["policy.md"], /14 days/);
    assert.match(files["policy.md"], /Legal holds/);
    const rule = files["cleanup.txt"] ?? files["cleanup.py"];
    assert.ok(rule.includes("days=7") && !rule.includes("hold"));
    const sample = rows(files["samples.csv"]);
    assert.deepEqual(
      sample.filter((r) => +r.age_days >= 7).map((r) => r.ticket),
      ["H-44", "H-45"],
    );
    assert.ok(+sample[0].age_days === 9 && sample[1].hold === "true");
    return (
      "H-44 at 9 days is within 14 days. H-45 is on legal hold. Both are marked expired by the " +
      "7-day predicate. The files do not demonstrate an actual deletion."
    );
  }
  if (tag === "Export") {
    const spec = JSON.parse(files["schema.json"]),
      sample = rows(files["sample.csv"]);
    assert.ok(spec.columns.includes("cents") && "amount" in sample[0]);
    assert.match(files["export.md"], /integer cents/);
    assert.match(files["export.md"], /before serialization/);
    const missing = only(sample.filter((r) => !r.currency)).order_id;
    return (
      "The consumer expects integer cents but receives decimal amount. " +
      missing +
      " lacks currency even with a " +
      spec.defaults.currency +
      " default. Import is ambiguous."
    );
  }
  if (tag === "Metrics") {
    const inputs = rows(files["sample.csv"]),
      latency = inputs.map((r) => +r.latency_ms).sort((a, b) => a - b)[Math.ceil(0.95 * inputs.length) - 1];
    const errors = sum(inputs, "errors"),
      requests = sum(inputs, "requests");
    assert.ok(files["policy.md"].includes("300 ms") && files["policy.md"].includes("1 percent"));
    assert.ok(latency > 300 && requests > 0 && errors * 100 > requests);
    return (
      "p95 is " +
      latency +
      " ms vs 300 ms. " +
      errors +
      "/" +
      requests +
      " errors (" +
      Math.round((100 * errors) / requests) +
      "%) exceed 1%. Both checks block release."
    );
  }
  assert.equal(tag, "Ops");
  for (const term of ["API before Web", "five-minute", "1%"]) assert.ok(files["policy.md"].includes(term));
  for (const term of ["Web first", "no rollback trigger or procedure"]) assert.ok(files["rollout.md"].includes(term));
  return (
    "Policy requires API before Web. The rollout reverses this and omits the executable rollback " +
    "sequence and five-minute canary threshold above 1% errors."
  );
}
