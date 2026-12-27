---
status: current
reviewed: 2026-12-28
---

# Troubleshoot a blocked task

[简体中文](troubleshooting.zh-CN.md) · [Handbook](../README.md)

| What you see | Check in order |
| --- | --- |
| `ENOENT … package.json` | Start at the repository root containing `package.json` and `Cargo.toml`. Run `npm run desktop:dev`. |
| PowerShell rejects npm.ps1 | Use `npm.cmd` in place of `npm`. |
| No Electron executable | Run `npm run setup` for a fresh install or `npm run setup:electron` to restore Electron. |
| Fetch reports `bad port` | A port can be free on the host and [blocked by Fetch](https://fetch.spec.whatwg.org/#port-blocking). Built-in services and HTTP snapshot previews filter dynamic assignments before publishing a URL. If you set an external port, choose an allowed one. |
| Port 1420 busy | Check for a previous development window and shut it down normally. |
| Cannot connect | Inspect connection mode, data path and [service logs](development-artifacts.md). Check readiness for an external endpoint. |
| Database too old | Stop Studio and follow [offline maintenance](recovery.md). Preserve the existing directory. |
| No work starts | Check pending approvals, workspace choice, automatic dispatch, active owners and capacity. |
| A model request needs recovery | Open the workspace conversation and check the request outcome. A missing receipt may still mean the provider processed it. Keep the original run and avoid resending until you can reconcile the result. Older records may lack a specific failure reason. |
| Tests passed, goal still open | Expand each requirement and check input revisions, test references and independent review. |
| Delete is waiting | Look for active operations or missing receipts. Reconcile unknown outcomes before retrying. |

If a process may already have written data, inspect the operation receipt and actual destination first. For a useful bug report, include the version, operating mode, time, redacted error and a minimal reproduction. Remove credentials, prompts and private project data.
