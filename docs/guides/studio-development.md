---
status: current
reviewed: 2026-12-22
---

# Build and debug Studio

[简体中文](studio-development.zh-CN.md) · [Handbook](../README.md)

Run these commands at the repository root on Windows x64. Install Node.js 22.12+, npm, Rust with the `x86_64-pc-windows-msvc` host, the MSVC C++ build tools and a Windows SDK. Confirm the host with `rustc -vV`.

~~~powershell
npm run setup
npm run desktop:dev
~~~

Setup runs the client's locked install and Electron setup. It replaces the installed client dependencies. Run it once on checkout or after dependency changes. The first build downloads the locked Node and Cargo dependencies. The assembled runtime includes the native service, supervisor, browser worker, exit monitor, CLI, offline migration tool and browser SDK.

~~~mermaid
flowchart LR
  A[Root npm script] --> B[tooling/development]
  B --> C[Verify native runtime]
  C --> D[Build host and preload]
  D --> E[Vite on port 1420]
  E --> F[Electron]
  F --> G[Supervisor]
  G --> H[Local service]
  H <-->|Private pairing| F
~~~

### Daily commands

| Goal | Command |
| --- | --- |
| Launch dev mode | `npm start` or `npm run dev` |
| Type-check both processes | `npm run typecheck` |
| Refresh the runtime | `npm run prepare:sidecar` |
| Build and open production assets | `npm run build` then `npm run desktop:run` |
| Package a Windows directory | `npm run desktop:pack` |
| Build the x64 NSIS installer | `npm run desktop:build` |

React and CSS hot-reload in development. Restart after changing the host, preload or service. Close Studio before replacing the runtime. Closing the window or stopping the launcher requests a graceful shutdown of the owned service. An external service keeps running independently.

### Isolated development and debugging

By default, development uses `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev`. An installed build uses `core`. For a disposable profile, open a new PowerShell session, run the following commands and close that shell after testing. The override changes the profile and logs only. It cannot select an executable.

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
npm run desktop:dev
~~~

In VS Code, **ZeekAgent: Full stack** starts the desktop host and attaches the renderer to the local Vite app. To debug Rust, choose **CoreService: Attach native** after startup. Use `fields.service_pid` from this launch’s `service_ready` event in `logs\studio-dev.log` under the profile. This is the verified `zeekagent-server.exe` process. Use matching symbols from `target\release` and keep the build that produced them.

**Database changes.** When a revision or framework changes, follow [the offline migration checklist](recovery.md) for the existing development profile. Keep migration out of app startup.

**Startup errors.** An occupied directory belongs to another process. Check the owner before reconnecting. For an incompatible or unfamiliar database, the connection dialog points to the data and log paths and offers the offline tool’s help. Keep the original directory intact. An old provider reference cannot cause the desktop to load an interpreter or install dependencies.

**Distribute.** Look under `.dev/studio-client/releases/electron`. Ship the entire unpacked directory or installer. Verify the package, third-party notices and signing status before distribution. A successful local build does not establish release signing.
