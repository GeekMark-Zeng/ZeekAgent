---
status: current
reviewed: 2026-12-19
---

# Protect and recover data

[简体中文](recovery.zh-CN.md) · [Handbook](../README.md)

| Need | Use |
| --- | --- |
| Continue a task | Inspect the session checkpoint and pending effects |
| Restore database records | Validate a backup and review the restore report |
| Recover project files | Inspect Git, task changes and file backups separately |

### Upgrade an existing Studio development database

The current revision is `current-26`. Verify the supported range using the build that will actually open the data.

1. Rehearse on an isolated old-format database. Test a failed upgrade, reopening, integrity and foreign keys. Inventory workspaces, sessions, messages and checkpoints in the existing profile.
2. Resolve active or uncertain operations. Exit Studio normally, verify service shutdown and run `npm run prepare:sidecar` at the root. Check that the data directory already exists and is the intended one.
3. Inspect the maintenance journal and compatibility help. Stop for an unknown revision or unfinished recovery.

~~~powershell
$dir = Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio\core-dev'
$py = '.\StudioClient\desktop-resources\core-runtime\python.exe'
& $py -I -m zeekagent database --data-dir $dir status
& $py -I -m zeekagent database --data-dir $dir upgrade --help
~~~

4. If current, verify without rewriting. For `current-11` through `current-25`, take a backup and use the command below after checking the path and free space. The legacy `current-10` path uses `compact`. Never replace an existing database with an empty one.

~~~powershell
& $py -I -m zeekagent database --data-dir $dir backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
& $py -I -m zeekagent database --data-dir $dir upgrade
~~~

5. Compare records, revision and integrity. Start `npm run desktop:dev` and open existing workspaces, sessions and checkpoints. Keep recovery material on failure. Only remove verified obsolete migration copies after ruling out rollback needs. Preserve user backups, unrecognized copies and other profiles.

### Restore after an interruption

Review `database --help` and the selected subcommand's help. Use `validate BACKUP_DIRECTORY` before `restore BACKUP_DIRECTORY`. Inspect `status` and review changed files, credentials, configuration and external effects before acknowledging the report with `activate`. Held tasks require a separate decision. For interrupted replacement follow the journal's `recover finish` or `recover rollback` path. Keep SQLite files and their journals together.
