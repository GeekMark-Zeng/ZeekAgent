---
status: current
reviewed: 2026-12-29
---

# Export an older profile and review a candidate offline

[简体中文](profile-migration.zh-CN.md) · [Handbook](../README.md) · [Recovery paths](recovery.md)

**Stop at review.** At the end of this page the candidate should be in `review`. Inspect history without transferring write ownership. Keep the original profile. For a backup of `native.sqlite3` use [native backup and recovery](native-recovery.md).

| Stage | Before continuing |
| --- | --- |
| [Prepare a copy](#prepare-a-private-transfer-package) | Stop the original service, verify the cold copy, programs and keys |
| [Export and import](#export-and-import) | Save `manifest_sha256`, select a separate target and check `status` |
| [Review](#review-the-candidate) | Check the digest, blockers, authority, identity, sessions and checkpoints |
| [Cut over](profile-cutover.md) | Decide separately after review. Standalone `activate` cannot activate a legacy import |

## Prepare a private transfer package

The [offline Rust command](../../tooling/migration/native/src/export/mod.rs) reads a stopped copy, validates the [source layout](../../tooling/migration/native/src/export/layouts.json) and exports data without launching an older service. A transfer package contains private history in readable form. Store it separately from your projects with locally restricted access.

| Source | Handling |
| --- | --- |
| `native.sqlite3` | Use [native backup and restore](native-recovery.md). |
| `zeek.db` at `current-26` | Export a separate cold copy read-only. The tool refuses the active database filename, hard links, redirects and pending journals. |
| `current-10` through `current-25` | The tool verifies a temporary copy, converts earlier layouts to the current record format and deduplicates checkpoint blocks. The original stays unchanged. |
| Unknown layout, unfinished restoration or corrupt checkpoint | Stop. Preserve the database, side files and keys. Review the original installation before making another cold copy. |

Rehearse on an isolated copy. Before the actual switch, stop admitting work and record workspace, session, message and checkpoint counts. Check long-running tasks, delegates, approvals, write leases and process ownership. Close every Studio instance using the profile, stop any separately managed service, and confirm that supervisors and maintenance tools have exited. Take a **fresh cold backup**. Keep the rehearsal copy separate from the profile that will take over.

Run the following PowerShell blocks separately at the root of the verified native source tree. The example targets development. Use absolute paths on a local fixed disk. Keep maintenance areas separate from service roots and managed workspaces, and allow room for temporary copies. The cold backup and transfer package contain private history. Protect them as you would the original profile. Stop on any failure.

1. Preserve the complete previous installation, a cold copy of the whole profile and the original system keyring. For an existing cutover registration, inspect `cutover-status`. Keep `service.lock`, `restore.pending.json` and SQLite side files intact.
2. Confirm `zeek.db` has no `-wal`, `-shm` or `-journal` files. Make a separate, byte-identical `cold.db` copy without hard links or directory junctions. In a separate data-only directory, copy existing `blobs/`, `config.yaml`, `mcp.json`, `AGENTS.md`, `home/.agents/AGENTS.md`, `agents/`, `skills/`, `mcp/`, `commands/`, `home/.agents/skills/`, `workflows/` and `plugins/` at their original relative paths. Exclude databases, service locks and maintenance journals.
3. Prepare a complete native build in a separate installation and keep the previous runtime intact. For development, run `npm run prepare:sidecar` and `npm run build` in advance and verify `desktop-resources/core-runtime`. If the existing runtime directory is protected, use an independently verified copy of the source tree. For an installed build, replace `core-dev` with `core` and point `$runtime` at the installation's `resources/core-runtime`.
4. Confirm that credentials are represented by protected references. The exporter rejects embedded keys in structured settings and retires event-signing material. A rejected export cannot be activated. Resolve the issue through the owning installation, then take a fresh copy.

## Export and import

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

### Check the read-only views in Studio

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

**Finish here for a rehearsal.** Retain the export manifest, protected originals and current `review_sha256`. Close the read-only service. For an approved transfer of ownership, continue to [cutover and rollback](profile-cutover.md).
