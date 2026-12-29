---
status: current
reviewed: 2026-12-29
---

# Build and debug Studio

[简体中文](studio-development.zh-CN.md) · [Handbook](../README.md)

**For everyday development**, start Studio from the root. It launches its own service. Use [standalone commands](core-service.md) only when you want to run the server separately.

[Daily commands](#daily-commands) · [Isolated profile and debugging](#isolated-development-and-debugging) · [Profiles and updates](#data-directories-and-application-updates) · [Release checks](#before-distributing-a-build)

## First build

Run these commands at the repository root on Windows x64. Install Node.js 22.12+, npm, Rust with the `x86_64-pc-windows-msvc` host, the MSVC C++ build tools and a Windows SDK. Confirm the host with `rustc -vV`.

~~~powershell
npm run setup
npm run desktop:dev
~~~

Setup runs the client's locked install and Electron setup. It replaces the installed client dependencies. Run it once on checkout or after dependency changes. The first build downloads the locked Node and Cargo dependencies. The assembled runtime includes the native service, supervisor, browser worker, exit monitor, CLI, offline migration tool and browser SDK.

The [launcher](../../tooling/development/start-desktop.mjs) prepares the Rust binaries before Electron starts. For a window-only startup measurement, close Studio and run `npm run prepare:sidecar` first. An unchanged [build fingerprint](../../tooling/packaging/sidecar-fingerprint.mjs) and matching file digests allow reuse. The fingerprint covers embedded service data, including the offline migration table layouts. A rebuild can take longer than the desktop test's 45-second launch window.

~~~mermaid
flowchart TD
  A[Root launcher] --> B[Prepare service and desktop]
  B --> F[Main Electron instance]
  F <-->|Dev window| E[Vite on port 1420]
  F --> G[Service supervisor]
  G --> H[Local service]
  H <-->|Private pairing| F
~~~

**Confirm startup.** The session list loads and connection settings identify the service profile. The development log records `service_ready` and this launch's process ID. A ready Vite listener on port 1420 proves the UI is reachable. Check [startup troubleshooting](troubleshooting.md) if Studio reports a connection problem.

## Daily commands

| Goal | Command |
| --- | --- |
| Launch dev mode | `npm start` or `npm run dev` |
| Type-check both processes | `npm run typecheck` |
| Refresh the runtime | `npm run prepare:sidecar` |
| Verify the bundled service offline | `npm run test:sidecar` |
| Open a production build | Run `npm run prepare:sidecar`, then `npm run build` and `npm run desktop:run`. The last command reuses the prepared assets. |
| Package a Windows directory | `npm run desktop:pack` |
| Build the x64 NSIS installer | `npm run desktop:build` |

React and CSS hot-reload in development. Restart after changing the host, preload or service. Close Studio before replacing the runtime. Closing the window or stopping the launcher requests a graceful shutdown of the owned service. An external service keeps running independently.

In development, the Electron instance that holds the profile lock asks its launcher to bind Vite to localhost:1420. If the port is occupied by another service, startup stops. A second launch during normal shutdown requests one reopen after cleanup. A stop from the launcher or a failed shutdown cancels that request.

## Check a standalone Windows installation

Copy [portable-service.mjs](../../tooling/development/portable-service.mjs) beside a trusted distribution. Open PowerShell in the directory containing `resources`. The following check uses the packaged Node runtime and requires no repository, compiler or model account.

~~~powershell
& '.\resources\core-runtime\browser_sdk\node.exe' '.\portable-service.mjs'
~~~

The script checks executable digests against the package receipt and uses a fresh temporary profile. A loopback fixture exercises chat, a refused and a permitted local read, HyperAgent dispatch, independent verification, Markdown export and answering an open question after restart. The summary includes the build fingerprint and request counts. Restricting the service search path to System32 on a development machine cannot prove that system libraries are absent. Record the separate clean Windows result before release.

**Node.js in a nested workspace.** A registered system Node keeps priority. If the verified bundled Node cannot determine the format of a standalone `.js` entry because a parent project is outside the grant, the launcher uses Node's virtual filesystem rooted at the workspace. Relative module reads still work. In this fallback, `__filename`, `__dirname` and `import.meta.url` may use virtual paths. Use the working directory for physical project paths, or add a valid `package.json` to specify module format. An invalid local manifest remains an error. The launcher does not create a manifest or request access to the parent.

## Isolated development and debugging

The default profile lives in `dev.zeekagent.studio` under `%LOCALAPPDATA%`. Development uses its `core-dev` directory. An installed build uses `core`. For a disposable profile, open a separate PowerShell window, run the following commands and close that shell after testing. The override changes the profile and logs only. It cannot select an executable.

Point `STUDIO_PROFILE_DIR` at the **parent** that contains `core-dev` or `core`. Studio checks the selected path before creating Electron state. A database directory or one of its descendants is rejected. Choose the original outer directory for existing history, or a separate empty directory for a new test.

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
npm run desktop:dev
~~~

In VS Code, **ZeekAgent: Full stack** starts the desktop host and attaches the renderer to the local Vite app. To debug Rust, choose **CoreService: Attach native** after startup. Use `fields.service_pid` from this launch’s `service_ready` event in `logs\studio-dev.log` under the profile. This is the verified `zeekagent-server.exe` process. Use matching symbols from `target\x86_64-pc-windows-msvc\release` and keep the build that produced them.

## Directory instructions

A session can use UTF-8 `AGENTS.md` files without enabling a model tool. Keep private guidance in the physical service profile. The service reads the common `home/.agents/AGENTS.md` in that profile, then `AGENTS.md` in the profile root. A server launched with an explicit `ZEEK_USER_HOME` uses `.agents/AGENTS.md` under that home for the common file. Keep an independent copy if that directory is external.

Workspace instructions follow the profile rules, from the project root down to the applicable directory. Together these files must fit within 4 MiB. Use regular files without hard links or junctions. Rules cannot expand the caller’s read or write authority. The observed context’s `instruction_sources` identify the exact retained versions.

A write affected by a new or changed rule returns `instructions_required` before changing the file. The next model input includes the current instructions. An original-byte copy checks both source and destination folders. Recursive deletion reuses the captured subtree. A delegated task on a private snapshot uses that snapshot’s readable files and its own edits.

## Data directories and application updates

Treat changes to the database revision or supported stored formats as an offline maintenance operation. Test a separate copy first. Follow [the recovery checklist](recovery.md) for the existing development profile and verify its workspaces, sessions and checkpoints. Studio never runs a migration on startup.

If the built-in service rejects the directory, open **Settings → General → Manage connection**. A legacy `zeek.db` needs offline migration. If a paired database cannot open, keep both directories and check `cutover-status` before proceeding. For an unrecognized layout, inspect the client diagnostic log (`studio-dev.log` in development) as well as the service log. The displayed `--help` command only lists available operations. Reconnecting does not migrate data.

| Profile | Entry and fresh database | Sibling for an offline conversion |
| --- | --- | --- |
| Development | `core-dev` | `core-dev.native` |
| Installed | `core` | `core.native` |

Browser previews live in `tmp/browser-previews/electron-dev` or `tmp/browser-previews/electron` under the Studio profile. Only a paired built-in service using the original entry can recover matching stale preview leases from that entry. External connections and converted profiles leave the old directory alone.

Choose a separate project directory. Workspaces cannot contain or sit inside the active service profile, the paired original, a retired restore source, the cutover backup or private Studio locations such as Electron data and browser previews. Directory links and separate Git metadata directories cannot grant access to these locations. Unrelated sibling directories remain available. After cutover or restore, HyperAgent can create a workspace under an authorized project parent.

### Protecting the runtime during observation

Keep the entry and its sibling in the same Studio directory. The entry retains the old database and its retirement marker. Once the operator activates the conversion, the connection dialog shows the physical sibling that holds the database, protected credentials, settings and attachments. If either directory changes identity, the marker no longer matches or the candidate awaits review, stop and inspect the offline status. Do not recreate a missing directory.

During observation, keep the exact service and previous program in place. A clean rollback releases the old writer only after both programs stop and the service proves there were no new writes or effects. If a rollback is held, resolve it through offline recovery. Completing observation permits program updates and permanently closes automatic rollback.

`npm run prepare:sidecar` checks the default profile root and any `STUDIO_PROFILE_DIR` before replacing binaries. It verifies the installed receipt before discarding the previous build. After an interruption, rerun that command with Studio closed. Keep any unresolved `.swap` directory for recovery.

**Protecting a release.** Before pairing programs, use complete, verified bundles with writable parent directories outside any project. For a read-only system installation, stage verified copies in a dedicated maintenance location accessible to the original account. Keep using the exact registered build during observation. The offline tool creates opaque `.zeekagent-runtime-*.hold` files beside each bundle. Each owner releases only its own files. Do not delete them. If preparation or forward repair was interrupted, repeat the same offline command with the same evidence.

Before changing files, the Windows installer checks the selected and previously registered directories. The uninstaller checks its application tree too. An installer that stops with code `73` has not authorized replacement. Close other maintenance operations and inspect the original profile with `cutover-status`. Preserve any protected profiles, backups and retained builds. Studio will not recreate a missing source when a paired or retired directory exists.

**Startup errors.** Check which process owns a busy directory before reconnecting. For an incompatible or unrecognized profile, preserve the original directory and use the paths shown in the connection dialog. The bundled `zeekagent-migrate.exe` can inspect cutover state and export a closed copy without running an earlier application. A stored model reference never authorizes installing software.

**Distribute.** Look under `.dev/studio-client/releases/electron`. Ship the entire unpacked directory or installer. Verify the package, third-party notices and signing status before distribution. A successful local build does not establish release signing.

The Windows packaging check uses MSVC `dumpbin` to inspect the imports of all six Rust programs, the execution broker and the browser SDK's Node binary. A working installation on a developer machine can mask missing VC runtime DLLs. The shipped Rust targets use a static CRT. This import check is one part of the clean Windows test.

## Before distributing a build

- Run `npm run test:build` for cache invalidation and interrupted runtime replacement, then `npm run test:windows-package` against the assembled image.
- Use the [offline handoff checks](recovery.md#verify-offline-behavior) for data and ownership. A passing import leaves the candidate in review. Validate the exact program and profile binding before activation.
- Keep generated profiles separate from working projects. For interactive recovery checks, open the conversation, compare its recorded diff and inspect a checkpoint under the original permission level. Do not approve an outstanding action just to make the check pass.
