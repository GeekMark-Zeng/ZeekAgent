// Private stopped copies for ordinary offline tests and packaged Studio checks.
// The reference cases contain only sanitized rows, typed data and project
// bytes. No executable schema, live identifiers, private skills or old keys.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, cpSync, mkdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { gunzipSync } from "node:zlib";
import { checkpointRows } from "./codec.mjs";

const [folder, scenario = "answer", program] = process.argv.slice(2);
const name = scenario === "--finished" ? "finished" : scenario;
assert.match(name, /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/);
const root = resolve(folder);
const fixture = new URL("./cases/" + name + ".json.gz", import.meta.url);
const data = JSON.parse(gunzipSync(readFileSync(fixture), { maxOutputLength: 8 * 1024 * 1024 }));
const layouts = JSON.parse(
  readFileSync(new URL("../../../tooling/migration/native/src/export/layouts.json", import.meta.url)),
);
const profile = join(root, "profile");
const assets = join(root, "assets");
const backup = join(root, name.startsWith("cutover") ? "cold.db" : "stopped.db");

function child(file) {
  assert.ok(file && !file.includes(":") && !file.includes("\\"));
  const path = resolve(root, file);
  assert.ok(path.startsWith(root + sep));
  assert.equal(relative(root, path).split(sep).join("/"), file);
  return path;
}

mkdirSync(root);
mkdirSync(profile);
mkdirSync(assets);
mkdirSync(join(assets, "blobs"));
writeFileSync(join(root, "prior-writer.exe"), "Synthetic retired writer seal", { flag: "wx" });
for (const path of data.workspaces) mkdirSync(child(path), { recursive: true });
for (const [path, value] of Object.entries(data.files)) {
  const file = child(path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, Buffer.from(value, "base64"), { flag: "wx" });
}
cpSync(assets, profile, { recursive: true });

const replacements = new Map();
for (let n = 0; n <= 4; n++) {
  const path = root.replaceAll("\\", "\\".repeat(2 ** n));
  replacements.set("@@HERE" + n + "@@", path);
  replacements.set("@@here" + n + "@@", path.toLowerCase());
}
for (const [index, project] of data.workspaces.entries()) {
  const stats = statSync(child(project), { bigint: true });
  replacements.set("@@DEV@@", stats.dev.toString());
  replacements.set("@@INO" + index + "@@", stats.ino.toString());
}
if (name === "repeated") {
  for (let index = 0; index < 12; index++) {
    const text = createHash("shake256", { outputLength: 12288 }).update(String(index)).digest("hex");
    replacements.set("@@SPAN" + index + "@@", text);
  }
}
function expand(value) {
  if (typeof value === "string") {
    for (const [token, insertion] of replacements) {
      if (value.includes(token)) value = value.replaceAll(token, () => insertion);
    }
    return value;
  }
  if (value && typeof value === "object") {
    if (value.$binary) return Buffer.from(value.$binary, "base64");
    if (Array.isArray(value)) return value.map(expand);
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, expand(v)]));
  }
  return value;
}
for (const config of data.tables.zeek_config_snapshots ?? []) {
  const current = expand(config.snapshot_json);
  const digest = "sha256:" + createHash("sha256").update(current).digest("hex");
  if (digest !== config.digest) replacements.set(config.digest, digest);
}
// The path is part of a user message in some captures. Bind the relocated
// bytes to the same references, including superseded message versions.
function sorted(value) {
  if (Array.isArray(value)) return value.map(sorted);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((key) => [key, sorted(value[key])]),
    );
  }
  return value;
}
function rebind(digest, value, prefix = "sha256:") {
  if (digest) {
    const raw = JSON.stringify(sorted(value));
    replacements.set(digest, prefix + createHash("sha256").update(raw).digest("hex"));
  }
}
for (const row of data.tables.zeek_messages ?? []) {
  if (row.content_json.includes("@@HERE")) rebind(row.content_digest, JSON.parse(expand(row.content_json)));
}
for (const row of data.tables.zeek_message_versions ?? []) {
  if (!row.snapshot_json.includes("@@HERE")) continue;
  const message = JSON.parse(expand(row.snapshot_json));
  rebind(message.content_digest, message.content_blocks);
}
for (const row of data.tables.zeek_hyper_inputs ?? []) {
  if (row.issuer_kind !== "user" || !row.text.includes("@@HERE0@@")) continue;
  rebind(row.content_digest, expand(row.text));
  const original = row.text.replaceAll("@@HERE0@@", "*".repeat(data.rootLength));
  const offset = (n) => original.slice(0, n).replaceAll("*".repeat(data.rootLength), () => root).length;
  for (const span of data.tables.zeek_hyper_source_spans ?? []) {
    if (span.source_input_id !== row.id) continue;
    for (const key of ["start_offset", "end_offset"]) {
      span[key] = offset(span[key]);
    }
    // An archived inspection references the exact quoted instruction.
    // Relocate the claim and its path receipt together, never invent proof.
    const proof = JSON.parse(span.evidence ?? "null");
    const run = data.tables.zeek_runs?.find((item) => item.id === proof?.run_id);
    if (!run) continue;
    const archived = JSON.parse(expand(run.snapshot_json));
    const phase = archived.phases.findLast((step) => step.phase === "verify");
    const report = phase?.details?.reports?.[proof.check];
    const [claim] = report?.report?.acceptance_items ?? [];
    const keys = Object.keys(report?.inspections ?? {});
    if (claim?.requirement !== expand(row.text) || keys.length !== 1) continue;
    rebind(keys[0], [claim.requirement, claim.evidence]);
    rebind(
      claim.criterion_id,
      [row.id, span.start_offset, span.end_offset, claim.requirement, proof.task_id],
      "criterion:",
    );
  }
  for (const notice of data.tables.zeek_hyper_notifications ?? []) {
    if (notice.purpose !== "final") continue;
    const refs = JSON.parse(notice.source_refs);
    for (const passage of refs.outcomes ?? []) {
      if (passage.source !== row.id) continue;
      passage.start = offset(passage.start);
      passage.end = offset(passage.end);
    }
    notice.source_refs = JSON.stringify(refs);
  }
}
data.tables = expand(data.tables);
data.graph = expand(data.graph);
const rows = { ...data.tables, ...checkpointRows(data) };
const fields = new Map();
const db = new DatabaseSync(join(profile, "zeek.db"));
try {
  db.exec("BEGIN");
  if (data.version >= 12 || name === "business-10") {
    // A historical installation can have the rebuilt, empty counter cache
    // before the durable work-item table exists.
    layouts.zeek_hyper_item_totals = { since: 10, columns: ["objective_id", "total"] };
  }
  for (const [table, schema] of Object.entries(layouts)) {
    if (schema.since > data.version) continue;
    const omit = [];
    if (table === "writes" && !data.taskPath) omit.push("task_path");
    if (table === "zeek_hyper_conversations" && data.earlyChats) omit.push("title", "created_at");
    if (table === "zeek_hyper_inputs" && data.version < 19) omit.push("alias_cutoff", "profile_edit");
    if (table === "zeek_workspaces") {
      if (data.version < 20) omit.push("purpose_revision");
      if (data.version < 19)
        omit.push(
          "display_name_key",
          "description",
          "aliases",
          "profile_modified_at",
          "directory_edits",
          "location_epoch",
        );
    }
    const cols = schema.columns.filter((col) => !omit.includes(col));
    for (const key of [table, ...cols]) assert.match(key, /^[a-z_0-9]+$/);
    fields.set(table, cols);
    const ddl = cols.map((col) =>
      table === "zeek_events" && col === "sequence"
        ? "sequence INTEGER PRIMARY KEY AUTOINCREMENT"
        : '"' + col + '"',
    );
    db.exec('CREATE TABLE "' + table + '" (' + ddl.join(",") + ")");
  }
  for (const [table, records] of Object.entries(rows)) {
    const cols = fields.get(table);
    assert.ok(cols, table);
    const query = db.prepare('INSERT INTO "' + table + '" VALUES (' + cols.map(() => "?").join(",") + ")");
    for (const record of records) {
      assert.equal(Object.keys(record).length, cols.length, table);
      query.run(
        ...cols.map((key) => {
          const v = record[key];
          assert.notEqual(v, undefined, table + "." + key);
          return typeof v === "number" && Number.isSafeInteger(v) ? BigInt(v) : v;
        }),
      );
    }
  }
  if (data.sequence != null) {
    db.exec("DELETE FROM sqlite_sequence WHERE name='zeek_events'");
    db.prepare("INSERT INTO sqlite_sequence(name,seq) VALUES('zeek_events',?)").run(BigInt(data.sequence));
  }
  db.exec("COMMIT");
} finally {
  db.close();
}
copyFileSync(join(profile, "zeek.db"), backup);
if (program) {
  const raw = execFileSync(
    resolve(program),
    ["export", "--stopped-copy", backup, "--assets", assets, "--output", join(root, "package")],
    { windowsHide: true, encoding: "utf8" },
  );
  const result = JSON.parse(raw);
  assert.match(result.manifest_sha256, /^[a-f0-9]{64}$/);
  writeFileSync(join(root, "transfer.sha256"), result.manifest_sha256, { flag: "wx" });
  console.log(JSON.stringify(result));
}
