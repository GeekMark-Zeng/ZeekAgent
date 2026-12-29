---
status: current
reviewed: 2026-12-29
---

# Back up and recover native profiles

[简体中文](native-recovery.zh-CN.md) · [Handbook](../README.md) · [Recovery paths](recovery.md)

Identify the physical profile in [recovery paths](recovery.md#identify-the-physical-data-directory) first. For `zeek.db` use [legacy import](profile-migration.md). Each path has different prerequisites for transferring write ownership.

| Goal | Stopping point |
| --- | --- |
| Create a protected backup | Run `backup`, save the digest separately, run `validate` and stop |
| Inspect saved history | Restore into a new directory, review status and read-only views, leave inactive |
| Use a recovered profile without pending work | Verify no blockers before deciding whether to activate a standalone copy |
| Resume unfinished runs | Select the required sibling at restore time, then [prepare each continuation](#continue-a-verified-native-run) |

Run the PowerShell examples in sections and stop on error. Point `$migrate` and `$server` to the maintenance and service executables from the same verified distribution. Use absolute paths and keep backups outside project directories.

~~~powershell
$runtime = Read-Host 'Verified core-runtime directory'
$migrate = (Resolve-Path -LiteralPath (Join-Path $runtime 'zeekagent-migrate.exe') -ErrorAction Stop).Path
$server = (Resolve-Path -LiteralPath (Join-Path $runtime 'zeekagent-server.exe') -ErrorAction Stop).Path
~~~

## Back up and restore a native profile

Set `$migrate` to the verified `zeekagent-migrate.exe`. Stop the service normally and select the physical directory containing `native.sqlite3`. Default protection requires the original user's OS keyring. If you independently manage an external backup key, pass `--key-env <name>` to backup, validation and restore. The variable name must start with `ZEEK_BACKUP_`. Keep key values off the command line.

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
~~~

Save `backup_sha256` separately, preserve the original and restore to a fresh directory. To continue eligible unfinished work, use the exact sibling path `$active + '.recovered'` for `$restored`. Choose it at restore time. Moving the restored files later breaks their identity.

### Validate the backup

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
~~~

For backup only, stop here. The next command creates a recovery profile.

### Restore into a new directory

~~~powershell
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
~~~

To reclaim unused database pages, replace the `restore` command above with `& $migrate compact --backup $backup --target $restored --backup-sha256 $sealed`. Reserve an additional two database sizes plus 64 MiB on the scratch volume. The tool checks record contents before and after compaction. It reports the old and new database sizes and bytes reclaimed. The source and backup stay intact. The new copy still rotates the epoch, revokes grants and enters review.

If `restore` or `compact` stops before the target appears, keep the protected backup, key and digest. Confirm that the process exited, then repeat that command. Treat abandoned scratch directories as private data and never start a service on them. If the target exists, inspect its status first.

### Inspect the recovered state

Read the result with `status --target <restored>`, then use the new `review_sha256` with `verify-profile --views --target <restored> --review-sha256 <digest>`. Restoration leaves the original entry unchanged. With an empty `blockers` list, verify that the original service is stopped and that credentials, settings and permissions match before running `activate --target <restored> --review-sha256 <digest>` on the independent copy.

If the report lists `incomplete_cutover`, the backup was taken before observation ended. The copy remains available for read-only review even if all runs had finished. Resolve the original cutover first. If the native service becomes the permanent owner, take another backup after `cutover-complete`.

## Continue a verified native run

Keep every service in the recovery chain stopped. Use a fresh protected backup from the current native writer. Its original directory, database identity, contents, workspace identities and permissions must still match. If the source is missing or has advanced, retain the candidate for read-only inspection and preserve any new input on the source.

| Source | When unfinished work can transfer |
| --- | --- |
| Standalone native profile | The backup contains a verifiable source identity. A backup predating this protection remains available for inspection. |
| Studio profile migrated from the legacy service | Complete observation with `cutover-complete` first. Only native runs created under the verified generation qualify. Keep the original `core-dev` and `core-dev.native` pair or its installed equivalent. Runs still owned by the legacy framework require the original historical review. |
| Activated native restore | Take a new backup of the **currently active physical directory**. An earlier handoff must still have its original identities, sealed files and writer guards. An independent restore of a finished native history may transfer eligible new work after activation. |
| Pending cutover, inactive restore, or missing evidence of prior ownership | Keep the candidate offline. Complete the original review or reconcile the missing evidence before making a fresh backup. |

For another handoff, use the immediate source as `$active` and append `.recovered` once more for `$restored`. For example, a recovery from `core-dev.native.recovered` uses `core-dev.native.recovered.recovered`. Every predecessor stays retired. The tool derives those fixed neighboring directories from the physical path. It cannot authorize a detached copy of a migrated history if the original handoff chain cannot be established.

| Eligible checkpoint | After activation |
| --- | --- |
| Paused before the next model step | Explicitly continue from the new checkpoint. |
| One unanswered `ask_user` call | Answer the existing question once. |
| One pending approval for an undispatched first `web_fetch` hop | Each transfer renews the pending approval version. Make a new one-time decision. An earlier version or reusable grant cannot approve it. |

Keep unfinished jobs, unknown effects, unconfirmed model requests, complex delegations and other unsupported boundaries in review. Never replay a tool or provider call to resolve uncertainty. For each eligible run, confirm the session, run and current review digest separately. Each successful step returns a new digest and leaves the run idle.

~~~powershell
$operatorName = Read-Host 'Operator'
$session = Read-Host 'Reviewed session_id'
$run = Read-Host 'Reviewed run_id'
$review = Read-Host 'Current review_sha256'
& $migrate prepare-resume --source $active --target $restored --operator $operatorName `
  --session-id $session --run-id $run --review-sha256 $review
~~~

After all runs are individually prepared, verify the latest review and its views again. Proceed only when `source_ownership` is the sole remaining blocker. The following command retires the original writer and activates the reviewed copy.

~~~powershell
$review = Read-Host 'Verified final review_sha256'
& $migrate activate --source $active --target $restored --review-sha256 $review
~~~

Keep each retired directory and its `restore.pending.json` marker intact. Until the new marker is installed, the original owner retains the work. If activation was interrupted after installing the marker and the candidate is still in review, keep both sides stopped and repeat exactly the same activation. Never remove a marker to reopen a retired writer. After confirming `activated`, start the service against the recovered directory. The Studio profile selection does not change automatically.

## Open an activated recovery in Studio

Keep predecessor services stopped. Use a verified native server and the actual activated recovery directory. Confirm that the retained `native.sqlite3` is present in `$restored`, then start a standalone service.

~~~powershell
if (!(Test-Path -LiteralPath (Join-Path $restored 'native.sqlite3') -PathType Leaf)) {
  throw 'The activated database is missing'
}
& $server --data-dir $restored --host 127.0.0.1 --port 0
~~~

Take `endpoint` from this launch's `STUDIO_CORE_READY` output. Use a second terminal to check `/readyz` and `/api/v1/health` at that address as described in [Run CoreService separately](core-service.md). In the Studio connection window, select the external service and enter that loopback address. Verify your workspaces, sessions and checkpoints. External connections lack built-in browser pairing and local adapter inspection. After closing Studio, press Ctrl+C in the service terminal. Check the new endpoint each time you restart.

Before taking ownership, the service checks the full inventory and digests of each retired native profile and any original Studio writer guard. Later starts verify every required guard and check the identity, size, last write time and pending SQLite journals of each retired native database. Early reviews without the file stamp require a full inventory check on each start. A missing or changed predecessor blocks startup. The quick check cannot detect every edit that preserves metadata. Retain the separate authenticated backups.

[Recovery paths](recovery.md) · [Offline checks](recovery.md#verify-offline-behavior) · [Standalone service](core-service.md)
