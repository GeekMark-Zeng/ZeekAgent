---
status: current
reviewed: 2026-12-30
---

# Your first workspace session

[简体中文](studio-client.zh-CN.md) · [Handbook](../README.md)

Start [Studio](studio-development.md) and [connect a model](providers-and-models.md). For a first session, choose a familiar project and check that a read-only task finds the right code. Remote models may receive messages, file excerpts and tool results. Check the project's data policy before sending.

![Workspace conversation with regression test results and a code diff](../assets/workbench.png)

## Set up the interface

Open **Settings → Appearance** to choose English or Simplified Chinese, adjust text size and select separate interface and code fonts. Changes take effect immediately across workspaces on this device.

Choose **Dark** or **Light** and pick a theme from the code samples. Each mode remembers its own choice. For example, select Iris Purple for dark and Mocha Brown for light, then choose **Follow system** to switch between them automatically. Code blocks, file previews and diffs share the syntax colors. Added and removed lines retain their green and red backgrounds.

![The Appearance page showing display mode, language and six dark editor themes](../assets/appearance.png)

## Learn the workbench with a read-only task

1. In **Sessions**, open a project folder and choose **New session**. Check the workspace name in the header. A workspace identifies a registered folder and can hold several independent conversations.
2. Select a tool-capable model and **Workspace read-only** in the composer. Try the message below, replacing “import” with a familiar feature.
3. Expand the execution trace to see which files were read. Open the cited paths and compare the call chain. If the agent read only documentation but claimed to run tests, execution evidence is still missing.

> Find the import entry point and show where data is first written. Cite files and line numbers. Keep this read-only.

To use a specific model for a project, choose workspace scope in Settings, confirm the directory and save **Default session model** in **Model assignments**. Other projects keep their choices. The [HyperAgent](hyperagent.md) coordinator model is separate.

## Preview Markdown before sending

In a workspace session or HyperAgent, type a message and click the eye in the upper-right corner of the input box, or press `Ctrl+Shift+M`. Check headings, lists, tables and fenced code. Click the pencil or press `Esc` to return to your selection.

<p><img src="../assets/markdown-draft.png" width="640" alt="A draft in Mocha Brown light mode with a checklist, highlighted JavaScript and an edit button in the upper-right corner"></p>

Preview runs locally. It keeps links inactive, displays HTML as text and shows image descriptions without loading remote images. **Send** submits the Markdown source. Copying a code block leaves the draft in place.

## Select the mode before sending

| Desired outcome | Choose near the composer | What to inspect |
| --- | --- | --- |
| Read or implement, with delegation if useful | Standard | Answer, changed files and applicable review results |
| Independently check each requirement | Goal (Standard with independent review) | Recorded checkpoint results and outstanding items |
| Let one agent decide how to test and repair | Sim | Actual execution, results and limitations |

Open **New task mode** in the workspace composer and choose **Goal** before sending a new task. The draft keeps its text. The selector shows Standard next to the Goal control. Click Goal again to restore the previous mode. The menu cannot change the policy of an active task. Follow-ups retain the original policy. Changing a default cannot raise permissions on that task. See the [mode comparison](../architecture/execution.md).

In a workspace composer you can also start with `/sim` or `/standard`. Sending either command alone changes the selection. Use `/goal on`, `/goal off` and `/goal status` separately. Turn off Goal before changing a Goal draft to Sim.

## Make a change you can check

Choose workspace write access when you intend to edit. State both the allowed scope and expected result in one message.

> Only change the import parser and its tests. Reject duplicate IDs and confirm that existing records stay intact. Run the regression and explain the result.

Inspect the edited files below that task's final reply. Open a file to check the diff and use the execution history to confirm that tests ran after the final edit. See [review and recovery](review.md).

## Interpret task status

| Signal | Action |
| --- | --- |
| Sending | Wait for local acknowledgement. Check pending state before sending again |
| Running or an unread dot | You can switch sessions. Read the completion, incomplete or cancellation label on return. Hover for message times |
| Approval or question | Check the path, arguments, working directory and reason. A one-time approval leaves the session permission unchanged |
| Answer saved, verification incomplete | Expand the explanation and inspect a gap or checkpoint. Files and the answer remain available. Viewing does not rerun checks |
| Unconfirmed model request | Open the workspace conversation to check the operation. Following a link does not send a new request. See [troubleshooting](troubleshooting.md) |

The Chinese interface localizes built-in tool names. Hover in the input estimate for original identifiers. Commands, file content and third-party tool names keep their original spelling.

Search finds earlier sessions. Archiving retains history. Deletion may remove private messages and attachments and can require stopping active work. Backups and exports have separate lifetimes. To change only future input, see [context controls](context.md).
