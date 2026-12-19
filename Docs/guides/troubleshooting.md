---
status: current
reviewed: 2026-12-19
---

# Troubleshoot a blocked task

[简体中文](troubleshooting.zh-CN.md) · [Handbook](../README.md)

| What you see | Check in order |
| --- | --- |
| `ENOENT … package.json` | Start at the folder containing `CoreService` and `StudioClient`. Use `npm run desktop:dev`. |
| PowerShell rejects npm.ps1 | Use `npm.cmd` in place of `npm`. |
| No Electron executable | Run `npm run setup` for a fresh install or `npm --prefix StudioClient run setup:electron` to restore Electron. |
| Port 1420 busy | Check for a previous development window and shut it down normally. |
| Cannot connect | Inspect connection mode, data path and [service logs](development-artifacts.md). Check readiness for an external endpoint. |
| Database too old | Stop Studio and follow [offline maintenance](recovery.md). Preserve the existing directory. |
| No work starts | Check pending approvals, workspace choice, automatic dispatch, active owners and capacity. |
| Tests passed, goal still open | Expand each requirement and check input revisions, test references and independent review. |
| Delete is waiting | Look for active operations or missing receipts. Reconcile unknown outcomes before retrying. |

If a process may already have written data, inspect the operation receipt and actual destination first. For a useful bug report, include the version, operating mode, time, redacted error and a minimal reproduction. Remove credentials, prompts and private project data.
