---
status: current
reviewed: 2026-12-19
---

# Build and debug Studio

[简体中文](studio-development.zh-CN.md) · [Handbook](../README.md)

Run from the repository root on Windows x64. Install Node.js 22.12+, npm and uv 0.13.15+. The build uses CPython 3.12.16. If uv is outside PATH, set `STUDIO_UV` to its absolute executable path. The development command also detects a local uv executable at `.tools/bootstrap/Scripts/uv.exe`.

~~~powershell
npm run setup
npm run desktop:dev
~~~

Setup runs the client's locked install and Electron setup. It replaces the installed client dependencies. Run it once on checkout or after dependency changes. Allow network access on the first build for runtime and SDK downloads.

~~~mermaid
flowchart LR
  A[Root npm script] --> B[tooling/development]
  B --> C[Prepare CoreService]
  C --> D[Build host and preload]
  D --> E[Vite on port 1420]
  E --> F[Electron]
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

React and CSS hot reload in dev. Restart after changing the desktop host, preload or service. Close Studio before replacing an in-use runtime. For a clean test, set `STUDIO_PROFILE_DIR` to an absolute temporary directory in a fresh shell. Close that shell afterwards.

**Debug.** Open the repository in VS Code, install its recommended Python debugger and run **ZeekAgent: Full stack**. The renderer attaches to Vite, the main process hosts IPC, and Python breakpoints map to the bundled service. This profile uses the development database unless overridden.

**Database changes.** When a revision or framework changes, follow [the offline migration checklist](recovery.md) for the existing development profile. Keep migration out of app startup.

**Existing model SDKs.** After moving the repository, Studio can rebind a desktop-owned virtual environment to the same Python release or a newer patch in the same minor series. Under exclusive service and SDK locks it checks the installation identity and platform, replaces only `pyvenv.cfg`, then probes the isolated interpreter. A failed probe restores the original file. A downgrade or a change of minor version requires explicit installation of the locked environment. Do not delete the development database to repair an SDK.

**Distribute.** Look under `.dev/studio-client/releases/electron`. Ship the entire unpacked directory or installer. Verify the package, third-party notices and signing status before distribution. A successful local build does not establish release signing.
