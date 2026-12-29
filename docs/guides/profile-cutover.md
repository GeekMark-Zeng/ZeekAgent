---
status: current
reviewed: 2026-12-29
---

# Cutover, observation and rollback

[简体中文](profile-cutover.zh-CN.md) · [Handbook](../README.md) · [Recovery paths](recovery.md)

Continue from [offline import and read-only checks](profile-migration.md). **Run these steps only for an approved cutover.** Keep both services stopped. Cutover transfers exclusive write ownership. Completing observation permanently closes automatic rollback. For a native backup, follow [native recovery](native-recovery.md).

## Before changing ownership

Continue in the PowerShell session from the previous page. In a new terminal, recover values from independently retained records. Never guess a path or digest.

| Variables | Meaning |
| --- | --- |
| `$entry`, `$candidate` | Original entry and reviewed native sibling |
| `$copy`, `$review` | Latest cold copy and current candidate review digest |
| `$legacy`, `$server`, `$migrate` | Original executable, actual target server and matching maintenance binary |
| `$binding`, `$pair` | Binding digest and command arguments obtained only after registration |

~~~mermaid
flowchart TD
  P[Register prepared] --> V[Verify binding]
  V --> A[Activate]
  A -->|No writes or effects| R[Check rollback]
  A -->|Keep native writer| C[Finish observation]
  A -->|Blocked| H[Preserve and reconcile]
~~~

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

### Verify the binding before activation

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

### Inspect startup and decide during observation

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

If the original service resumed work, stop it cleanly. Follow [package preparation](profile-migration.md#prepare-a-private-transfer-package) again to prepare a current cold copy, assets and complete transfer package. Keep the previous backup, cutover record and retired candidate. New work must come from the same legacy database in its original directory. The tool checks the generation, event position, workspace identities and current backup. Stop if a recovery marker or unfinished restore remains, an identity changed or any required material is unavailable.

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

[Runtime updates](studio-development.md) · [Offline checks](recovery.md#verify-offline-behavior)
