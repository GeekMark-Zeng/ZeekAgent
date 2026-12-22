---
status: current
reviewed: 2026-12-22
---

# Protect and recover data

[简体中文](recovery.zh-CN.md) · [Handbook](../README.md) · [Studio startup and updates](studio-development.md)

| Need | Use |
| --- | --- |
| Continue a task | Inspect the session checkpoint, unresolved writes, external requests and approvals first. Resending can repeat an operation or charge. |
| Recover project files | Check Git, task changes and project backups. Restoring the service database cannot undo external actions. |
| Move from the legacy service to Rust | Import, review and switch to a separate profile below. Studio never migrates on startup. |
| Already using the native service | See [Back up and restore a native profile](#back-up-and-restore-a-native-profile). |

## Identify the physical data directory

| Studio build | Stable entry and fresh native profile | Native profile after a conversion |
| --- | --- | --- |
| Development | `core-dev` | `core-dev.native` |
| Installed | `core` | `core.native` |

The default parent is `%LOCALAPPDATA%\dev.zeekagent.studio`. If you set `STUDIO_PROFILE_DIR`, check the selected parent. After switching, the entry retains `zeek.db` and the retired writer marker. Its sibling holds `native.sqlite3`, settings, credential references and attachments. Studio's connection dialog shows the physical data directory. **Keep both original directories in place**. If one goes missing, the binding changes or review is pending, inspect the offline status before proceeding. Never create an empty replacement.

~~~mermaid
flowchart LR
  A[Cold backup] --> B[Import a new profile]
  B --> C[Read-only review]
  C --> D[Bind profiles and executables]
  D --> E[Verify then activate]
  E --> F[Observe]
  F -->|No new writes or effects| G[Rollback eligible]
  F -->|Checks passed| H[Complete]
~~~

## Prepare the legacy profile and transfer package

Rehearse on an isolated copy. Before the actual move, record workspace, session, message and checkpoint counts. Resolve active tasks and operations with unknown results. Exit Studio normally, confirm the service, supervisor and maintenance processes have stopped, then take a fresh cold backup. Run the following PowerShell blocks separately at the repository root. The example targets development. Use absolute paths on a local fixed disk. Keep maintenance areas separate from service roots and managed workspaces, and allow room for temporary copies. Stop on any failure.

1. Preserve the complete legacy runtime, a cold copy of the whole profile and the original system keyring. Use the legacy service's maintenance command to check `database --data-dir <entry> status`. For an unfinished legacy restore, consult that version's help and journal before selecting `recover finish` or `recover rollback`. For an existing cutover registration, use `cutover-status`. Keep `service.lock`, `restore.pending.json` and all SQLite side files intact.
2. Confirm `zeek.db` has no `-wal`, `-shm` or `-journal` files. Make a separate, byte-identical `cold.db` copy without hard links or directory junctions. In a separate data-only directory, copy existing `blobs/`, `config.yaml`, `mcp.json`, `agents/`, `skills/`, `mcp/`, `commands/`, `home/.agents/skills/`, `workflows/` and `plugins/` at their original relative paths. Exclude databases, service locks and maintenance journals.
3. Keep the two service executables at distinct stable locations. If the installer protects the legacy runtime directory, prepare a separate complete native build and keep the old installation intact. The locked legacy Python environment is only for offline export. The exporter reads `current-26` directly, backs up, validates and upgrades `current-11` through `current-25` on a temporary copy, compacts `current-10` first and rejects unknown revisions.

~~~powershell
$entry = Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio\core-dev'
$candidate = $entry + '.native'
$runtime = Read-Host 'Verified native runtime directory'
$migrate = Join-Path $runtime 'zeekagent-migrate.exe'
$server = Join-Path $runtime 'zeekagent-server.exe'
$legacy = Read-Host 'Original service executable'
$python = Read-Host 'Locked legacy development Python executable'
$copy = Read-Host 'Cold copy of zeek.db'
$assets = Read-Host 'Data-only assets directory'
$package = Read-Host 'New transfer directory'
& $python -I -B tooling/migration/profile_export.py --stopped-copy $copy --assets $assets --output $package
~~~

Save `manifest_sha256` separately from the package. Choose unused paths for both `$candidate` and `$package`. The manifest digest confirms the import source only.

~~~powershell
$manifest = Read-Host 'Saved manifest_sha256'
& $migrate import --package $package --target $candidate --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Import failed' }
& $migrate status --target $candidate
~~~

## Review the candidate

At `stage=review`, inspect `review_sha256`, the report and `blockers`. Record each decision and its new digest. Keep unknown results unresolved until evidence supports a decision.

| Finding | Offline action |
| --- | --- |
| Interrupted legacy provider availability test | Only after individual review, if `interrupted_provider_probes` lists an unreferenced job without other owners, run `archive-probe --target <candidate> --review-sha256 <current digest> --job-sha256 <one digest> --operator <operator>`. This archives that job without retrying. Result and usage stay unknown. |
| Suspended task or an already accepted answer | Use `prepare-resume` or `apply-answer` respectively. Supply `--target`, `--package`, `--review-sha256`, `--session-id` and `--run-id`. Check status again. Preparing a cursor leaves the task dormant. |
| Unverified origin, permission, credential or external effect | Retain the originals and report for investigation. Leave the block in place and avoid resubmitting requests. |

~~~powershell
$review = Read-Host 'Approved review_sha256'
& $migrate verify-profile --views --target $candidate --review-sha256 $review
~~~

For a client inspection, run `& $server --data-dir $candidate --review-sha256 $review` separately. Connect only to this run's local endpoint and confirm `/readyz` reports `mode` as `history-review`. Inspect original workspaces, sessions, messages, checkpoints, attachments and permissions. Check integrity and counts, then close the read-only service.

## Switch and roll back

As the original OS user, resolve all outstanding blockers before binding. Select the executable used by the legacy service and the exact native executable that will run during observation. Keep both programs, both profile directories, the cold copy and credentials unchanged throughout observation.

~~~powershell
$operatorName = Read-Host 'Operator'
& $migrate cutover-prepare --source $entry --target $candidate --backup-copy $copy `
  --legacy-program $legacy --service-program $server --operator $operatorName --review-sha256 $review
~~~

Save `binding_sha256` independently. The entry's `restore.pending.json` now carries a `zeekagent.retired-writer.v1` marker to fence the legacy writer. If preparation was interrupted, check the registration first. Only an identical repeat of the same preparation can repair a missing guard.

~~~powershell
$binding = Read-Host 'Saved binding_sha256'
& $migrate cutover-status --target $candidate
~~~

Compare the independently stored binding digest, programs, backup and directories. Confirm `prepared` before verification.

~~~powershell
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-verify @pair
~~~

Check the result is `verified` and make a separate activation decision. The standalone `activate` command for restored copies cannot replace this step.

~~~powershell
& $migrate cutover-activate @pair
~~~

After `active`, launch the bound build through the usual entry, for example `npm run desktop:dev` in development. Verify the physical data directory and open existing workspaces, sessions and checkpoints. Exit Studio and check the first write, first external effect and `rollback_barrier` in `cutover-status`. Initialization alone can cause a real write.

| Decision with both services stopped | Command and requirements |
| --- | --- |
| Return to the legacy service | `& $migrate cutover-rollback @pair`. Requires an intact binding, proof of no new writes or effects and open observation. Confirm `retired` before starting the original service. |
| Rollback blocked | If a new write or effect caused `held`, review it before running `& $migrate cutover-resume @pair` on the same native profile. Keep both services stopped while investigating any other gap in evidence. |
| Complete observation | `& $migrate cutover-complete @pair` permanently closes automatic rollback. The old writer remains fenced. Program updates can resume. Keep the original entry and marker. |

`npm run prepare:sidecar` checks the default and currently selected isolated profiles before replacing binaries. After an interruption, keep `core-runtime.swap` and rerun the command with Studio closed. Preserve user backups and unrecognized copies. Remove only known obsolete staging copies once verification is complete and recovery no longer depends on them.

## Back up and restore a native profile

Set `$migrate` to the verified `zeekagent-migrate.exe`. Stop the service normally and select the physical directory containing `native.sqlite3`. Default protection requires the original user's OS keyring. If you independently manage an external backup key, pass `--key-env <name>` to backup, validation and restore. The variable name must start with `ZEEK_BACKUP_`. Keep key values off the command line.

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
~~~

Save `backup_sha256` separately, preserve the original and restore to a fresh directory.

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
~~~

Read the result with `status --target <restored>`, then use the new `review_sha256` with `verify-profile --views --target <restored> --review-sha256 <digest>`. After reviewing credentials, settings, permissions and external effects, use `activate --target <restored> --review-sha256 <digest>` for the independent restored copy. Restoration leaves the original entry unchanged and paused tasks on hold.
