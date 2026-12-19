---
status: current
reviewed: 2026-12-19
---

# Find data and logs

[简体中文](development-artifacts.zh-CN.md) · [Handbook](../README.md)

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
