---
status: current
reviewed: 2026-12-27
---

# Run CoreService separately

[简体中文](core-service.zh-CN.md) · [Handbook](../README.md)

Studio normally manages a bundled service. Use the standalone entry for HTTP development, service debugging or a dedicated test profile.

~~~powershell
npm run core:setup
npm run core:cli -- --version
npm run core:dev
~~~

`core:setup` builds the native programs from the locked Cargo workspace. A standalone launch uses `--data-dir`, then `ZEEK_DATA_DIR`, then `.dev/core-service/local`, in that order. Read-only migration review always requires an explicit `--data-dir`. Relative paths start at the repository root. Startup never upgrades or overwrites a legacy database. See [recovery](recovery.md) before selecting old data.

### Check readiness in a second terminal

~~~powershell
Invoke-RestMethod http://127.0.0.1:8765/readyz
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
Invoke-RestMethod http://127.0.0.1:8765/api/v1/capabilities
~~~

Use `npm run core:dev -- --port 8766` to select another port. Point Studio's external connection at the matching loopback URL. Stop the standalone process with Ctrl+C. Only one service can own a data directory at a time.

### Runtime tools

Use `npm run core:cli -- provider-runtime --help` to inspect a local adapter and `npm run core:cli -- database --help` for the offline maintenance program. Run `npm run core:cli -- health` or `npm run core:cli -- workspaces` to check the running service. Place `--endpoint 127.0.0.1:8766` before the command to select a different port.

Keep the [HTTP service](../reference/api/api-reference.md) on loopback. Host and Origin checks are part of its local trust model.

### Browse workspaces and sessions

`workspaces` and `sessions` each return one page of JSON. The default is 50 entries. Set `--limit` from 1 to 200 on the first request. In PowerShell, use npm's silent mode so that only JSON reaches `ConvertFrom-Json`.

~~~powershell
$first = npm.cmd run --silent core:cli -- workspaces --archived false --limit 20 | ConvertFrom-Json
$first.items | Select-Object id, name
if ($first.next_cursor) {
    npm.cmd run --silent core:cli -- workspaces --archived false --cursor $first.next_cursor
}
if ($first.items.Count) {
    npm.cmd run --silent core:cli -- sessions --workspace $first.items[0].id --limit 20
}
~~~

Keep the same filters when passing `next_cursor` to `--cursor`. A null value marks the last page. Use `--snapshot-cursor` with the returned `snapshot_cursor` to reopen page one at the original page size. If the snapshot expires, start again without either cursor.

Omit `--archived` to include active and archived entries. Use `--archived` for archived entries or `--archived false` for active entries. `--deleted` returns only maintenance metadata for deleted entries. For direct child sessions, add `--parent-session` with the parent ID.
