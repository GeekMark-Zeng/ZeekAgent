import assert from "node:assert/strict";

// Limit direct database probes to an unambiguous, ordinary table with a known event shape.
// The schema is supplied by the submission. Never treat an arbitrary name as SQL.
export function eventTable(db) {
  const rows = db.prepare(`
    SELECT t.name FROM pragma_table_list AS t
    WHERE t.schema='main' AND t.type='table' AND t.name NOT GLOB 'sqlite_*'
      AND EXISTS (SELECT 1 FROM pragma_table_info(t.name, 'main') WHERE name='seq')
      AND (SELECT count(*) FROM pragma_table_info(t.name, 'main') WHERE name IN ('request','body','payload')) = 1
  `).all();
  assert.equal(rows.length, 1, "Expected exactly one event log with a sequence and a single payload.");
  const [{ name }] = rows;
  assert.match(name, /^[a-zA-Z_][a-zA-Z0-9_]*$/, "Unsupported event log identifier.");
  return name;
}
