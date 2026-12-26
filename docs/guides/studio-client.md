---
status: current
reviewed: 2026-12-26
---

# Your first workspace session

[简体中文](studio-client.zh-CN.md) · [Handbook](../README.md)

Start [Studio](studio-development.md) and [test a model](providers-and-models.md). A workspace is a registered folder. A session keeps one conversation in that workspace. A task can span multiple tool calls and checkpoints.

![Workspaces, conversation and file preview in Studio](../assets/workbench.png)

### Read before writing

1. In Sessions, open a project folder and select **New session**. Check the workspace name in the header.
2. Choose the model and read-only permission. Ask *“Trace one input from the command line to storage. Cite the entry point and the write.”*
3. Expand execution history to check the actual files read. If the evidence is insufficient, ask for a narrower check or specify a missing path.

### Make a change

Choose workspace write access only when you want edits. Specify the scope and a testable outcome. For example, *“In the parser only, reject duplicate IDs. Add a regression test and run it.”*

| Signal | What to do |
| --- | --- |
| Sending | The local service has not confirmed receipt yet. Check the pending state before resending. |
| Running indicator | Switch sessions freely. A completion dot identifies unseen work. |
| Approval or question | Review the target and limits. For a host command, read the script or exact argument list, the working directory and the reason. Approving once does not change your session permission. |
| Final message | Inspect [changed files](review.md), test failures and any unmet requirements. |

Hover for a timestamp. Use search for older sessions. Archiving retains history. Deletion can remove private messages and attachments and may require stopping active work. Backups and exported copies have separate lifetimes.
