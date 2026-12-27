---
status: current
reviewed: 2026-12-27
---

# Protect and recover data

[简体中文](recovery.zh-CN.md) · [Handbook](../README.md) · [Studio startup and updates](studio-development.md)

| Need | Use |
| --- | --- |
| Continue a task | Inspect the session checkpoint, unresolved writes, external requests and approvals first. Resending can repeat an operation or charge. |
| Recover project files | Check Git, task changes and project backups. Restoring the service database cannot undo external actions. |
| Move from the legacy service to Rust | Import, review and switch to a separate profile below. Studio never migrates on startup. |
| Already using the native service | See [Back up and restore a native profile](#back-up-and-restore-a-native-profile). |

## Continue or replay a task

| Starting point | Action | What happens |
| --- | --- | --- |
| The run paused at a confirmed boundary | In the conversation, choose **Continue from checkpoint**. | The service rechecks the same run and preserves its completed operations. Resolve any uncertain effect first. |
| You need a separate run starting at an earlier step | In **Checkpoints**, expand the task and choose **Preview recovery**. Inspect the paths, operations and warnings, then choose **Review replay** and **Start replay**. | A new turn opens in the same conversation. Its context ends at the selected step. It uses the current workspace files. Earlier permits, pending questions and verdicts do not transfer. |

The checkpoint preview does not restore files to an earlier version. A replay may repeat work or incur usage charges. If the preview expires or the work changes, inspect a new preview. When the new run finishes quickly, the conversation follows its accepted ID and keeps the earlier answer in the transcript. [Recovery tests](../verification/README.md#verify-checkpoint-recovery) cover continuation, isolation and stale decisions.

## Reset Studio on Windows

Use **Settings → General → Local service → Factory reset** while connected to the built-in service. Finish running tasks and save any exports outside Studio storage. Resetting a profile permanently removes its history and local recovery options. A database backup alone may be unusable without its credential keys.

1. Choose **Review reset**, type `RESET` and select **Exit and review**. Studio closes its browser, service and database. No data has been erased at this point.
2. Check the path and counts in the separate Windows dialog. **No** is the default. Choose **Yes** only for the intended profile. Do not launch another instance during maintenance.
3. Wait for the success message, then open Studio again with the same profile. Register your projects and configure model connections again.

| Scope | Result |
| --- | --- |
| Active profile | Clears the local database, sessions, attachments, checkpoints, workspace registrations, encrypted credentials, managed logs, browser state and preferences. |
| Migrated database | Checks the independent receipt and completes observation through the bundled migration tool before retiring both databases. Automatic rollback ends. |
| Backups and keys | Removes identified automatic upgrade and cutover backups. Only matching Windows vault entries for an unshared default profile are eligible. Isolated profiles keep potentially shared system keys. A second installation sharing the data home keeps shared connection settings. |
| Outside this profile | Preserves project files, programs, external services, other profiles, manual exports and unrecognized backups. Deleting a saved connection does not revoke a provider key. |

If the review detects a busy service, outstanding SQLite journal, overlapping project, link or unverifiable migration, stop and resolve it first. Keep program reservations, original receipts and any remaining `.studio-reset-*` folders if cleanup was interrupted. A partial cleanup message means some files or keys may remain. Do not assume that closing the window completed a reset.

## Identify the physical data directory

| Studio build | Stable entry and fresh native profile | Native profile after a conversion |
| --- | --- | --- |
| Development | `core-dev` | `core-dev.native` |
| Installed | `core` | `core.native` |

The default parent is `%LOCALAPPDATA%\dev.zeekagent.studio`. If you set `STUDIO_PROFILE_DIR`, check the selected parent. After switching, the entry retains `zeek.db` and the retired writer marker. Its sibling holds `native.sqlite3`, settings, credential references and attachments. The connection dialog shows the physical data directory. **Keep both original directories in place**. If one goes missing, the binding changes or review is pending, inspect the offline status before proceeding. Never create an empty replacement.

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

## Prepare a private transfer package

The [offline Rust command](../../tooling/migration/native/src/export/mod.rs) reads a stopped copy, validates the [source layout](../../tooling/migration/native/src/export/layouts.json) and exports data without launching an older service. A transfer package contains private history in readable form. Store it separately from your projects with locally restricted access.

| Source | Handling |
| --- | --- |
| `native.sqlite3` | Use [native backup and restore](#back-up-and-restore-a-native-profile). |
| `zeek.db` at `current-26` | Export a separate cold copy read-only. The tool refuses the active database filename, hard links, redirects and pending journals. |
| `current-10` through `current-25` | The tool verifies a temporary copy, converts earlier layouts to the current record format and deduplicates checkpoint blocks. The original stays unchanged. |
| Unknown layout, unfinished restoration or corrupt checkpoint | Stop. Preserve the database, side files and keys. Review the original installation before making another cold copy. |

Rehearse on an isolated copy. Before the actual switch, stop admitting work and record workspace, session, message and checkpoint counts. Check long-running tasks, delegates, approvals, write leases and process ownership. Close every Studio instance using the profile, stop any separately managed service, and confirm that supervisors and maintenance tools have exited. Take a **fresh cold backup**. Keep the rehearsal copy separate from the profile that will take over.

Run the following PowerShell blocks separately at the root of the verified native source tree. The example targets development. Use absolute paths on a local fixed disk. Keep maintenance areas separate from service roots and managed workspaces, and allow room for temporary copies. The cold backup and transfer package contain private history. Protect them as you would the original profile. Stop on any failure.

1. Preserve the complete previous installation, a cold copy of the whole profile and the original system keyring. For an existing cutover registration, inspect `cutover-status`. Keep `service.lock`, `restore.pending.json` and SQLite side files intact.
2. Confirm `zeek.db` has no `-wal`, `-shm` or `-journal` files. Make a separate, byte-identical `cold.db` copy without hard links or directory junctions. In a separate data-only directory, copy existing `blobs/`, `config.yaml`, `mcp.json`, `AGENTS.md`, `home/.agents/AGENTS.md`, `agents/`, `skills/`, `mcp/`, `commands/`, `home/.agents/skills/`, `workflows/` and `plugins/` at their original relative paths. Exclude databases, service locks and maintenance journals.
3. Prepare a complete native build in a separate installation and keep the previous runtime intact. For development, run `npm run prepare:sidecar` and `npm run build` in advance and verify `desktop-resources/core-runtime`. If the existing runtime directory is protected, use an independently verified copy of the source tree. For an installed build, replace `core-dev` with `core` and point `$runtime` at the installation's `resources/core-runtime`.
4. Confirm that credentials are represented by protected references. The exporter rejects embedded keys in structured settings and retires event-signing material. A rejected export cannot be activated. Resolve the issue through the owning installation, then take a fresh copy.

~~~powershell
$profileRoot = if ($env:STUDIO_PROFILE_DIR) {
  $env:STUDIO_PROFILE_DIR
} else {
  Join-Path $env:LOCALAPPDATA 'dev.zeekagent.studio'
}
$entry = Join-Path $profileRoot 'core-dev'
$candidate = $entry + '.native'
$runtime = (Resolve-Path -LiteralPath '.\desktop-resources\core-runtime' -ErrorAction Stop).Path
$migrate = Join-Path $runtime 'zeekagent-migrate.exe'
$server = Join-Path $runtime 'zeekagent-server.exe'
$legacy = Read-Host 'Original service executable'
$copy = Read-Host 'Cold copy of zeek.db'
$assets = Read-Host 'Data-only assets directory'
$package = Read-Host 'New transfer directory'
& $migrate export --stopped-copy $copy --assets $assets --output $package
if ($LASTEXITCODE -ne 0) { throw 'Export failed' }
~~~

Save `manifest_sha256` separately from the package. Choose unused paths for `$candidate` and `$package` for the initial import. If an interruption leaves `loading`, repeat `import` only with the same build, complete package and original digest. If the source, baseline or relationships differ, preserve the interrupted copy and start over in a separate directory.

~~~powershell
$manifest = Read-Host 'Saved manifest_sha256'
& $migrate import --package $package --target $candidate --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Import failed' }
& $migrate status --target $candidate
if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect candidate' }
~~~

For an isolated conversion in one step, use `& $migrate upgrade --stopped-copy $copy --assets $assets --package $package --target $candidate` in place of the two commands above. Choose new directories for both outputs. Keep both returned digests. This uses the same export, validation and import paths and still requires review and a separate switch. If interrupted before you saved the manifest digest, repeat the conversion from the trusted cold copy using new output directories.

### Interrupted file replacement

A previous restoration may have left a `zeek.restore-journal/1` record in `restore.pending.json`. Keep the original intact. Use a **separate** local snapshot containing the journal, the complete `rescue_<id>` set and the prepared `.restore_<id>` directory. Exclude service locks. Obtain the journal digest and original absolute directory from the independently retained maintenance record. A retired writer guard must stay in place and cannot be used with this command.

~~~powershell
$snapshot = Read-Host 'Separate copy of the interrupted restoration'
$recorded = Read-Host 'Original recorded data directory'
$extract = Read-Host 'New extraction directory'
$journal = Read-Host 'Trusted lowercase SHA-256 of restore.pending.json'
& $migrate recover finish --snapshot $snapshot --recorded-directory $recorded `
  --journal-sha256 $journal --target $extract
if ($LASTEXITCODE -ne 0) { throw 'Recovery was blocked' }
~~~

Use `finish` for the prepared database or `rollback` to extract the previous bytes, even if the prepared database is damaged. Both check every recorded rescue digest before publishing a new directory. The command leaves the source and marker untouched and returns `stopped.db` for independent review. If `side_files` is true, preserve the entire set and obtain a consistent closed copy before export. Extraction does not activate a service or clear a restore hold.

## Review the candidate

At `stage=review`, inspect `review_sha256`, the report and `blockers`. Check `status` and record the new digest separately after each decision. Both `prepare-resume` and `apply-answer` require `--target`, `--package`, `--review-sha256`, `--session-id` and `--run-id`. Process one run at a time.

| Finding | Offline action |
| --- | --- |
| `cutover_required` | A legacy import requires a paired cutover. At `review`, verify and register the original as described below. If an earlier build already marked a copy `activated` without a valid registration, keep both services stopped. Preserve both histories and reconcile new work and external effects before proceeding. Never overwrite the copy with a new import. |
| `credentials` | Check the credential references, environment variables and keyring as the original OS user. Initial `cutover-prepare` checks credentials before fencing the legacy writer. If a registration already exists, keep both services stopped and check `cutover-status`. |
| `workspace_intake_reimport_required` | An earlier candidate omitted or changed a workspace’s HyperAgent intake policy or revision. Keep both services stopped. For an unregistered candidate, preserve the old copy and import the verified package into a fresh target. Save the new review digest and verify again. |
| `coordinator_selection_reimport_required` | An earlier candidate disagrees with the original HyperAgent settings. Follow the same reimport procedure and verify the saved model and provider. |
| `provider_catalog_reimport_required` | An earlier review missed user providers declared in the archived `config.yaml` or disagreed with the retained catalog. Import into a fresh directory and check the user selection and workspace overrides separately. |
| `provider_source_conflict` | The archived user file enables a provider that the original catalog deleted or disabled. Reconcile the selection in the original service before taking a new cold backup. Keep revoked credentials and unapproved workspace endpoints inactive. |
| `history_hyper_config` | Check the original settings for malformed records, repeated keys, invalid switches or a provider without a model. Resolve the problem in the original service before making a new cold copy. Never edit the transfer package. |
| Interrupted legacy provider availability test | Only after individual review, if `interrupted_provider_probes` lists an unreferenced job without other owners, run `archive-probe --target <candidate> --review-sha256 <current digest> --job-sha256 <one digest> --operator <operator>`. This archives that job without retrying. Result and usage stay unknown. |
| Paused or waiting for input or approval | Use `prepare-resume` only for a verified checkpoint with a known origin, permission and prior effects. The run remains idle. After activation the user must explicitly resume, answer or decide the one pending approval. |
| Received answer awaiting processing | Use `prepare-resume` directly. If you first reduce the saved answer with `apply-answer`, use the returned digest to run `prepare-resume` afterward. Avoid sending the answer twice. |
| `pending_write_reservation_requires_review` | Run `prepare-resume` for each eligible run. A completed main-agent write can retain its reservation only when the owner, invocation, generation, path, successful receipt and file snapshot agree. The reservation prevents conflicting work and grants no write authority. Keep the candidate inactive and investigate any remaining reservations in the original service. |
| Other unfinished jobs, active delegates, workflows, unresolved writes or processes | Keep the candidate inactive. Before registering a switch, reconcile each result in the original service, stop it and repeat the cold backup and import. Keep unresolved items blocked. |
| Unverified origin, permission, credential or external effect | Retain the originals and report for investigation. Leave the block in place and avoid resubmitting requests. |

~~~powershell
$review = Read-Host 'Approved review_sha256'
& $migrate verify-profile --views --target $candidate --review-sha256 $review
if ($LASTEXITCODE -ne 0) { throw 'Candidate verification failed' }
~~~

For a client inspection, run `& $server --data-dir $candidate --review-sha256 $review` separately. Connect only to this run's local endpoint and confirm `/readyz` reports `mode=history-review`. Inspect workspaces, sessions, messages, checkpoints, diffs and historical permissions. Check attachment references against the offline integrity results. This listener does not expose attachment downloads, credentials or write operations. Press Ctrl+C and wait for the read-only service to exit before continuing.

In the session view, check the saved permission level and execution environment. They describe the historical session and grant no access to the review service. Open HyperAgent to read the saved model selection even when the conversation list is empty. A missing value stays unreported.

Review checks each recorded workspace against its original intake choice and revision. This includes a switch back to `inherit`. A workspace with no recorded choice starts at `inherit` revision 1. A previous `blockers=[]` alone does not prove that these settings survived.

**HyperAgent starts disabled on new profiles and imports from current-10 or current-11.** Profiles from current-12 through current-26 preserve the old implicit activation when the setting or its `enabled` field was absent. Automatic dispatch still requires an explicit grant. A saved disable takes priority over a remembered dispatch preference. Reading history never starts a job or retries an unknown effect.

The **Read only** status has a tooltip with the service value `read_only_review`. Studio displays the saved coordinator selection without resolving credentials. When a generated provider ID is hidden, hover over the model to check the full reference. After activation, an explicit model with a missing or replaced provider needs a deliberate reselection. Choose the intended provider in the coordination model menu before sending work.

## Switch and roll back

As the original OS user, confirm `blockers=[]` and make sure the previous service is still stopped. Set `$legacy` to the actual legacy service executable and `$server` to the exact executable the desktop will start during observation. A separate copy from `target/release` cannot substitute for it even with the same digest. Keep both programs and profile directories, the stopped original database, the cold copy and credentials intact. Avoid rebuilds and program replacements during observation.

For a Studio `core-runtime`, keep the complete installation and `studio-runtime.json` in place. The maintenance tool checks the current receipt against every shipped file and records the previous installation’s inventory. A changed file or linked program can block the switch. Keep the old installation closed throughout observation.

Keep `legacy_runtime_sha256` and `server_runtime_sha256` with the other preparation results when present. Older registrations and standalone development binaries retain their executable binding. For these, preserve and verify the corresponding application source and dependency environment separately.

~~~powershell
$operatorName = Read-Host 'Operator'
& $migrate cutover-prepare --source $entry --target $candidate --backup-copy $copy `
  --legacy-program $legacy --service-program $server --operator $operatorName --review-sha256 $review
if ($LASTEXITCODE -ne 0) { throw 'Cannot register cutover' }
~~~

Save the complete result independently, including `binding_sha256`, `manifest_sha256`, `source_epoch_sha256`, `target_epoch_sha256` and `server_sha256`. The entry's `restore.pending.json` now carries a `zeekagent.retired-writer.v1` marker to fence the legacy writer. **Never run legacy `recover` against this marker.** If preparation was interrupted, check the registration first. Only an identical repeat of the same preparation can repair a missing guard.

~~~powershell
$binding = Read-Host 'Saved binding_sha256'
& $migrate cutover-status --target $candidate
~~~

Compare the independently stored binding digest, programs, backup and directories. Confirm `prepared` before verification.

New registrations record the last sequence allocated by the stopped legacy service in `source_position` and its event retention boundary in `source_retention_floor`. The tool checks both against the byte-identical cold copy, even when retention has removed every event. `projection_position` identifies the candidate's position after import and review, which may include events created during conversion. Earlier registrations recorded only the projection position. The current tool shows `null` for the two unrecorded legacy fields and preserves the original binding and rollback conditions. Use the migration tool and server from the same release when registering a new pair.

If an earlier registration requires reimport, stop the switch. Check `cutover-status` and use the rollback rules below before preparing a replacement. A verified pair with an intact guard and no new writes or effects can still retire during observation. If registration stopped at `prepared` before the guard was installed, keep both services stopped. Confirm the binding and repeat the identical `cutover-prepare` before attempting rollback. Never create or edit the guard by hand.

~~~powershell
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-verify @pair
if ($LASTEXITCODE -ne 0) { throw 'Cutover verification failed' }
~~~

Both `cutover-verify` and `cutover-activate` recheck the original user's credentials, programs, directory identities, source and backup. Confirm `verified` and make a separate activation decision. The standalone `activate` command for restored copies cannot replace this step.

~~~powershell
& $migrate cutover-activate @pair
if ($LASTEXITCODE -ne 0) { throw 'Activation failed' }
~~~

After `active`, launch the bound build through the usual entry. For development, `npm run desktop:run` uses the prepared build. If `npm run desktop:dev` reports a runtime replacement is needed, stop and inspect the build. Check the physical directory and open existing workspaces, sessions and checkpoints. Exit Studio and review `first_write`, `first_effect` and `rollback_barrier` in `cutover-status`. Loading settings for the first time can cause a real write.

Once active, open an old task with a retained browser report to check its screenshots and original process logs. These records remain historical. Viewing them cannot satisfy a new verification request. Exporting a session with attachments includes completed logs and creates a job, so defer exports while you need the option to roll back.

| Decision with both services stopped | Command and requirements |
| --- | --- |
| Return to the legacy service | `& $migrate cutover-rollback @pair`. Requires an intact binding, proof of no new writes or effects and open observation. If the stage is `retired` but the guard remains, keep both services stopped and repeat the same command. It rechecks both programs, credentials, backup, configuration and history. Start the original service only after confirming `retired` and successful guard removal. |
| `held` after a missing credential or other failed check | Keep both services stopped and inspect the log. Retry `& $migrate cutover-rollback @pair` only if `first_write` and `first_effect` are both null and the original credentials and binding can be restored. The command rechecks the evidence. A replacement backup fails even with identical bytes. |
| `held` after a write or external effect | Preserve both histories and reconcile the new work. After review, run `& $migrate cutover-resume @pair` on the same native profile. Keep both services stopped while evidence is missing. |
| Complete observation | `& $migrate cutover-complete @pair` permanently closes automatic rollback. The old writer remains fenced and program updates can resume. Both Studio and standalone services still verify the original directory identity and guard at restart. Keep both intact. |

`npm run prepare:sidecar` checks the default and currently selected isolated profiles and the reservations beside the runtime before replacing binaries. During observation, keep both complete packages and every registered repair build outside your workspaces. A standalone development program reserves only its file. After an interruption, keep `core-runtime.swap` and rerun the command with Studio closed. Preserve user backups and unrecognized copies. Remove only known obsolete staging copies once verification is complete and recovery no longer depends on them.

### Migrate again after rollback

If the original service resumed work, stop it cleanly. Repeat the steps above to prepare a current cold copy, assets and complete transfer package. Keep the previous backup, cutover record and retired candidate. New work must come from the same legacy database in its original directory. The tool checks the generation, event position, workspace identities and current backup. Stop if a recovery marker or unfinished restore remains, an identity changed or any required material is unavailable.

On Windows, use `cutover-status` to confirm that the previous registration is `retired` with both `first_write` and `first_effect` unset. If rollback was interrupted, keep both services stopped and retry `cutover-rollback` with the previous binding first. The legacy writer guard and that binding's program reservations must all have been released. Keep `$candidate` set to the original `core-dev.native` or `core.native`. Use the **current** cold copy, transfer package and independently saved manifest digest for `$copy`, `$package` and `$manifest`.

~~~powershell
$previous = Read-Host 'Saved retired binding_sha256'
& $migrate cutover-archive --target $candidate --binding-sha256 $previous `
  --backup-copy $copy --package $package --manifest-sha256 $manifest
if ($LASTEXITCODE -ne 0) { throw 'Archive verification failed' }
~~~

Confirm `archived` and check both digests. The entire retired candidate now resides in the adjacent `core-dev.retired\<previous binding digest>` or `core.retired\<previous binding digest>`. Existing archives remain intact. Keep this folder outside all projects. If the response is lost, keep the services stopped and repeat the same command before starting another import. After confirming the archive, run `import` with the current package and repeat review, preparation, verification and activation. The new candidate will have a new review digest and binding. Preserve the earlier directories and backups. Never move or replace an active profile by hand.

### Approve a repair build during observation

Use this path only if `first_write` is set, observation remains open and the registered native build needs replacement. Keep both services stopped and preserve both generations, all unresolved effects, the original backup and the legacy program. Prepare a separate verified build for the same database revision. Compare the saved cutover record with `cutover-status` and obtain the new server's lowercase SHA-256 independently from the approved release.

~~~powershell
$repairRuntime = Read-Host 'Approved repair runtime directory'
$migrate = Join-Path $repairRuntime 'zeekagent-migrate.exe'
$repairServer = Join-Path $repairRuntime 'zeekagent-server.exe'
$repair = @(
  '--target', $candidate,
  '--binding-sha256', (Read-Host 'Saved current binding_sha256'),
  '--manifest-sha256', (Read-Host 'Saved manifest_sha256'),
  '--source-epoch-sha256', (Read-Host 'Saved source_epoch_sha256'),
  '--target-epoch-sha256', (Read-Host 'Saved target_epoch_sha256'),
  '--current-server-sha256', (Read-Host 'Saved current server_sha256'),
  '--service-program', $repairServer,
  '--service-sha256', (Read-Host 'Independently approved replacement server SHA-256'),
  '--operator', (Read-Host 'Operator')
)
& $migrate cutover-rebind @repair
if ($LASTEXITCODE -ne 0) { throw 'Rebinding failed' }
& $migrate cutover-status --target $candidate
~~~

The transition leaves the profile `held`. Check `repairs`, `first_write` and `first_effect`. The original marker still matches `owner_binding_sha256`. Save the new `binding_sha256` separately for subsequent maintenance. If interrupted, check the status and repeat the identical command with the original arguments while still held. A stale request cannot resume a different build. Keep the profile offline if any source record, credential, backup, or directory identity cannot be verified.

~~~powershell
$binding = Read-Host 'Newly verified binding_sha256'
$pair = @('--target', $candidate, '--binding-sha256', $binding)
& $migrate cutover-resume @pair
~~~

Start only the approved replacement after confirming `active`. This changes the program authorized for the same native profile. A bound Studio package requires another complete package. Keep all registered builds at their original locations until observation ends. Interrupted effects still require reconciliation, and rollback to the legacy writer remains blocked.

## Back up and restore a native profile

Set `$migrate` to the verified `zeekagent-migrate.exe`. Stop the service normally and select the physical directory containing `native.sqlite3`. Default protection requires the original user's OS keyring. If you independently manage an external backup key, pass `--key-env <name>` to backup, validation and restore. The variable name must start with `ZEEK_BACKUP_`. Keep key values off the command line.

~~~powershell
$active = Read-Host 'Stopped native profile directory'
$backup = Read-Host 'New protected backup directory'
& $migrate backup --source $active --target $backup
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
~~~

Save `backup_sha256` separately, preserve the original and restore to a fresh directory. To continue eligible unfinished work, use the exact sibling path `$active + '.recovered'` for `$restored`. Choose it at restore time. Moving the restored files later breaks their identity.

~~~powershell
$sealed = Read-Host 'Saved backup_sha256'
& $migrate validate --backup $backup --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Backup validation failed' }
$restored = Read-Host 'New inactive profile directory'
& $migrate restore --backup $backup --target $restored --backup-sha256 $sealed
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
~~~

To reclaim unused database pages, replace the `restore` command above with `& $migrate compact --backup $backup --target $restored --backup-sha256 $sealed`. Reserve an additional two database sizes plus 64 MiB on the scratch volume. The tool checks record contents before and after compaction. It reports the old and new database sizes and bytes reclaimed. The source and backup stay intact. The new copy still rotates the epoch, revokes grants and enters review.

If `restore` or `compact` stops before the target appears, keep the protected backup, key and digest. Confirm that the process exited, then repeat that command. Treat abandoned scratch directories as private data and never start a service on them. If the target exists, inspect its status first.

Read the result with `status --target <restored>`, then use the new `review_sha256` with `verify-profile --views --target <restored> --review-sha256 <digest>`. Restoration leaves the original entry unchanged. With an empty `blockers` list, verify that the original service is stopped and that credentials, settings and permissions match before running `activate --target <restored> --review-sha256 <digest>` on the independent copy.

If the report lists `incomplete_cutover`, the backup was taken before observation ended. The copy remains available for read-only review even if all runs had finished. Resolve the original cutover first. If the native service becomes the permanent owner, take another backup after `cutover-complete`.

### Continue a verified native run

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

### Open an activated recovery in Studio

Keep predecessor services stopped. Use a verified native server and the actual activated recovery directory. Confirm that the retained `native.sqlite3` is present in `$restored`, then start a standalone service.

~~~powershell
if (!(Test-Path -LiteralPath (Join-Path $restored 'native.sqlite3') -PathType Leaf)) {
  throw 'The activated database is missing'
}
& $server --data-dir $restored --host 127.0.0.1 --port 0
~~~

Take `endpoint` from this launch's `STUDIO_CORE_READY` output. Use a second terminal to check `/readyz` and `/api/v1/health` at that address as described in [Run CoreService separately](core-service.md). In the Studio connection window, select the external service and enter that loopback address. Verify your workspaces, sessions and checkpoints. External connections lack built-in browser pairing and local adapter inspection. After closing Studio, press Ctrl+C in the service terminal. Check the new endpoint each time you restart.

Before taking ownership, the service checks the full inventory and digests of each retired native profile and any original Studio writer guard. Later starts verify every required guard and check the identity, size, last write time and pending SQLite journals of each retired native database. Early reviews without the file stamp require a full inventory check on each start. A missing or changed predecessor blocks startup. The quick check cannot detect every edit that preserves metadata. Retain the separate authenticated backups.

## Verify offline behavior

From the repository root, run `cargo test --locked -p zeekagent-history -p zeekagent-migrate` with Node.js installed for the [synthetic fixture builder](../../tests/compatibility/rust_history/fixture.mjs). It recreates isolated copies, exercises the real export command and checks the review and ownership transitions. No model account is needed.

On 27 December 2026, 75 synthetic source copies produced matching logical checkpoint and entity stream digests, file inventories and workspace identities in a comparison with the previous exporter. The [handoff tests](../../tooling/migration/native/tests/handoff.rs) covered all 17 supported source revisions. Checks for revisions 10, 24 and 26 also reopened the original diff and verification result after a separate edit to the live workspace. These checks cannot confirm that a specific profile still has its original credentials and project paths. Verify those locally before activation.

The [offline maintenance tests](../../tooling/migration/native/tests/maintenance.rs) interrupted a real restoration after the first decrypted block. The incomplete copy could not start. Repeating the operation with the same sealed backup produced an inactive candidate for review. The tests also checked space reclamation, cold conversion, damaged journals, both recovery choices and Windows path aliases.
