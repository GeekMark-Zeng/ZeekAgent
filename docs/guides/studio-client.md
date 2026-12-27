---
status: current
reviewed: 2026-12-28
---

# Your first workspace session

[简体中文](studio-client.zh-CN.md) · [Handbook](../README.md)

Start [Studio](studio-development.md) and [test a model](providers-and-models.md). A workspace is a registered folder. A session keeps one conversation in that workspace. A task can span multiple tool calls and checkpoints.

![Workspaces, conversation and file preview in Studio](../assets/workbench.png)

### Choose the task mode

To use one model for a project, open **Settings → Workspace → Model assignments** and check the folder name before saving **Default session model**. This leaves other workspaces unchanged. The coordinator model is chosen separately in HyperAgent.

Select **Sim** for a single agent that decides how to test, repair and finish. Read the final reply for what it actually checked. Choose **Standard** for delegation or formal review. Enabling **Goal** selects Standard for the new task. Turning Goal off before sending restores your draft selection. A follow-up keeps the existing task’s policy and permissions.

### Read before writing

1. In Sessions, open a project folder and select **New session**. Check the workspace name in the header.
2. Choose the model and read-only permission. Ask *“Trace one input from the command line to storage. Cite the entry point and the write.”*
3. Expand execution history to check the actual files read. If the evidence is insufficient, ask for a narrower check or specify a missing path.

### Make a change

Choose workspace write access only when you want edits. Specify the scope and a testable outcome. For example, *“In the parser only, reject duplicate IDs. Add a regression test and run it.”*

| Signal | What to do |
| --- | --- |
| Sending | The local service has not confirmed receipt yet. Check the pending state before resending. |
| Running indicator | The current activity shares a row with the reply timestamp and fork action. Hover over the reply to see the time. Switch sessions freely. A dot marks an unread result. Its label distinguishes completed, incomplete and cancelled work. |
| Approval or question | Review the target and limits. For a host command, read the script or exact argument list, the working directory and the reason. Approving once does not change your session permission. |
| Final message | Inspect [changed files](review.md), test failures and any unmet requirements. |
| Answer saved, verification incomplete | Open the line under the answer for evidence gaps and continuation options. For a single gap, read the recorded explanation there or open the corresponding checkpoint. The files and answer remain visible. A failed check does not trigger a restart. |
| Model request unconfirmed | Follow the HyperAgent update to the workspace session. Check the operation before taking further action. Opening a link does not repeat a request. |

Hover for a timestamp. Use search for older sessions. Archiving retains history. Deletion can remove private messages and attachments and may require stopping active work. Backups and exported copies have separate lifetimes.

In Chinese, built-in tools have descriptive names. Hover over a tool in the input estimate to see its identifier. Commands, file contents and external tool names retain their original spelling.
