---
status: current
reviewed: 2026-12-29
---

# Protect and recover data

[简体中文](recovery.zh-CN.md) · [Handbook](../README.md) · [Studio startup and updates](studio-development.md)

**Identify what needs recovery.** Checkpoints resume work. Project history restores external files. Offline maintenance handles the service profile. A factory reset permanently deletes data.

| Situation | Start here |
| --- | --- |
| An interrupted request, paused task or earlier step | [Session checkpoints](#continue-or-replay-a-task) |
| Undo a change | [Edited files and Git diff](review.md), then the project's own version history or backup |
| Back up or restore a native database | [Native backup, validation and restore](native-recovery.md) |
| Bring an older profile into the current service | [Separate import and read-only review](profile-migration.md). Studio does not migrate at startup |
| A reviewed candidate is ready to switch or roll back | [Transfer write ownership](profile-cutover.md) |
| Intentionally erase this profile | [Factory reset](#reset-studio-on-windows). Check scope and backups first |

**Stop if** the active writer is uncertain, an external effect has an unknown result, paths no longer match the originals or a directory contains conflicting database markers. Preserve the source, logs, system keys and receipts. Avoid resending, deleting locks or renaming directories to dismiss a warning.

## Continue or replay a task

| Starting point | Action | What happens |
| --- | --- | --- |
| The run paused at a confirmed boundary | In the conversation, choose **Continue from checkpoint**. | The service rechecks the same run and preserves its completed operations. Resolve any uncertain effect first. |
| You need a separate run starting at an earlier step | In **Checkpoints**, expand the task and choose **Preview recovery**. Inspect the paths, operations and warnings, then choose **Review replay** and **Start replay**. | A new turn opens in the same conversation. Its context ends at the selected step. It uses the current workspace files. Earlier permits, pending questions and verdicts do not transfer. |

The checkpoint preview does not restore files to an earlier version. A replay may repeat work or incur usage charges. If the preview expires or the work changes, inspect a new preview. When the new run finishes quickly, the conversation follows its accepted ID and keeps the earlier answer in the transcript. [Recovery tests](../verification/README.md#verify-checkpoint-recovery) cover continuation, isolation and stale decisions.

## Identify the physical data directory

| Studio build | Stable entry and fresh native profile | Native profile after a conversion |
| --- | --- | --- |
| Development | `core-dev` | `core-dev.native` |
| Installed | `core` | `core.native` |

The default parent is `%LOCALAPPDATA%\dev.zeekagent.studio`. If you set `STUDIO_PROFILE_DIR`, check the selected parent. After switching, the entry retains `zeek.db` and the retired writer marker. Its sibling holds `native.sqlite3`, settings, credential references and attachments. The connection dialog shows the physical data directory. **Keep both original directories in place**. If one goes missing, the binding changes or review is pending, inspect the offline status before proceeding. Never create an empty replacement.

## Back up and restore a native profile

For `native.sqlite3`, use [native backup and recovery](native-recovery.md). For backup only, stop after validation. To continue unfinished tasks you must choose the correct destination before restoring. Review the candidate separately and keep your daily profile intact.

## Prepare a private transfer package

Use [export and import](profile-migration.md) for an older profile only. Start with a separate stopped cold copy and retain attachments, settings, credentials and the original application. Keep private transfer packages out of repositories.

## Review the candidate

Check the [report, blockers and read-only UI](profile-migration.md#review-the-candidate). Verify data, configuration, recorded permissions and checkpoints. A readable history does not authorize writes.

## Switch and roll back

Follow the [cutover checklist](profile-cutover.md) for registration, verification and activation. A single launch during observation can produce real writes and affect rollback. Recheck before completing observation.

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

## Verify offline behavior

From the repository root, run `cargo test --locked -p zeekagent-history -p zeekagent-migrate` with Node.js installed for the [synthetic fixture builder](../../tests/compatibility/rust_history/fixture.mjs). It recreates isolated copies, exercises the real export command and checks the review and ownership transitions. No model account is needed.

On 27 December 2026, 75 synthetic source copies produced matching logical checkpoint and entity stream digests, file inventories and workspace identities in a comparison with the previous exporter. The [handoff tests](../../tooling/migration/native/tests/handoff.rs) covered all 17 supported source revisions. Checks for revisions 10, 24 and 26 also reopened the original diff and verification result after a separate edit to the live workspace. These checks cannot confirm that a specific profile still has its original credentials and project paths. Verify those locally before activation.

The [offline maintenance tests](../../tooling/migration/native/tests/maintenance.rs) interrupted a real restoration after the first decrypted block. The incomplete copy could not start. Repeating the operation with the same sealed backup produced an inactive candidate for review. The tests also checked space reclamation, cold conversion, damaged journals, both recovery choices and Windows path aliases.
