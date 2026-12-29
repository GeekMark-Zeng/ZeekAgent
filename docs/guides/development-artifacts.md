---
status: current
reviewed: 2026-12-29
---

# Find data and logs

[简体中文](development-artifacts.zh-CN.md) · [Handbook](../README.md)

**Start with the active profile.** In Studio open Settings → General → Manage connection and read the data and log paths. A standalone server, test profiles and an installed build can coexist. Check the active connection before using default paths.

## Default locations

| Windows location | Contents |
| --- | --- |
| `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev` | Daily Studio development database and resources |
| `%LOCALAPPDATA%\dev.zeekagent.studio\core` | Installed application profile |
| `%APPDATA%\dev.zeekagent.studio\connection.json` | Connection preferences |
| `%LOCALAPPDATA%\dev.zeekagent.studio\logs` | Desktop and service logs, including `studio-dev.log` and `core-dev.log` |
| `.dev/core-service/local` | Default standalone profile created by the root command |
| `.dev/studio-client/releases/electron` | Unpacked application and installer output |

Use an absolute `STUDIO_PROFILE_DIR` for an isolated desktop test. Its own data, connection settings and logs take precedence. External services manage their own data directory.

Keep temporary files under `.dev/core-service` or `.dev/studio-client`, grouped by task. Inspect owners and outstanding operations before cleanup. Never bulk-delete `.dev` assuming it contains only caches. See [offline maintenance](recovery.md).

## Which log to read

| Symptom | Start with | Record |
| --- | --- | --- |
| Window fails to open or connect | Launcher terminal and `studio-dev.log` | Startup time, `service_ready` and actual profile |
| Connected but work stays queued | Matching session and service log | Working copy readiness, approvals and other active work |
| Reply present but verification incomplete | Checkpoint for that reply | Missing requirement, relevant file and command. Keep private history out of reports |

After cutover the active data may be in `core-dev.native` or `core.native`. The original entry still protects the binding. Exclude it from cache cleanup.

## Reclaim build space

| Directory | Before removing anything |
| --- | --- |
| `target/debug/incremental` | Cargo can regenerate these files. Wait for all builds and tests using this working tree to finish. |
| `.dev/rust` | Separate scratch targets and disposable test cases from the offline Cargo cache, sealed inputs, review profiles and cold copies. A short directory name does not establish ownership. |
| `.dev/studio-client/tmp` and `.dev/studio-client/cache` | Check for live desktop, browser and installer processes. Keep the tools and inputs needed to reproduce the current package. |

Use `cargo clean --profile dev --dry-run` from the workspace to estimate the full debug cleanup. It covers more than incremental compilation. Do not remove registered programs, a selected test runtime, an unfinished `.swap` operation, a `.hold` marker or a backup needed for [recovery](recovery.md). Windows can count the same hard-linked file under several names. Check free disk space after cleanup.
