---
status: current
reviewed: 2026-12-30
---

# Coordinate several workspaces

[简体中文](hyperagent.zh-CN.md) · [Handbook](../README.md)

Use a workspace session for a change confined to one project. Use HyperAgent when you want to discuss a plan, delegate or combine work. A conversation can contain several goals with separate acceptance records.

~~~mermaid
flowchart LR
  U[One request] --> H[HyperAgent]
  H --> A[API workspace]
  H --> B[Web workspace]
  A --> C[Findings with links]
  B --> C
  C --> H
~~~

The coordinator model governs HyperAgent decisions. The work order and workspace configuration determine the execution model and harness. Check both before a comparison and verify the actual settings in the dispatched task.

You can [preview Markdown](studio-client.md#preview-markdown-before-sending) before sending a table of assignments. Previewing a draft leaves the current task, permissions and dispatch settings unchanged.

## Three checks before dispatch

1. Check that HyperAgent is enabled in General settings. Inspect **Automatically start workspace tasks** in dispatch settings. This option applies to new instructions. Existing plans keep the authorization recorded on submission. A visible plan can still be waiting to run.
2. Verify registration paths in the workspace directory. Resolve ambiguous names first. State the deliverable for each workspace and which steps depend on upstream files.
3. Review permissions and Goal under **Task settings** by the composer. Refer explicitly to the current objective for a follow-up. Ask for a separate task when you want a separate outcome.

## Try a read-only release check

> Have API check the order response and Web check the checkout page. Keep both read-only. Report any field mismatches and show where each side reads or writes the field.

Register the two folders first. Check **Task settings** beside the composer. Permission and Goal choices apply to new tasks. A follow-up keeps its existing scope. Confirm the exact folder when several names match.

| Message | Expected route |
| --- | --- |
| What would option two cost? | Discussion |
| Follow up on this task and check empty orders. | Append to the same goal, even after delivery |
| Continue. | Clarify if the intended action is ambiguous |
| Start a separate task for exports. | New goal |

Right-click a message to reply to it. Click the quote to return. A quote gives context without expanding permissions.

**Workspace or folder?** In “Dispatch one ticket to the Release workspace, write note.md”, the registered workspace is the root. A later “only under Release/” still restricts edits to the folder inside it. The service separates the opening address only when one verified recipient owns the original passage. It preserves the original message and checks the remaining instructions verbatim.

## Read progress

A changed-file check, an evidence gap being investigated or a repair can generate a short update without a model request. Click the workspace link to inspect the original exchange. In the workspace conversation, select the HyperAgent sender to jump to the original request. Your own follow-ups keep the You label. Optional progress excerpts have a separate preference. Required approvals stay in the source session.

New profiles show progress in the conversation. Turning off **Show progress in the objective conversation** hides those excerpts while keeping decision requests and results visible. A hidden excerpt stays unread until viewed. **Show stage reminders on the navigation icon** affects the badge independently. Restoring the setting makes earlier messages available again without another model request.

Open a work item in Activity to inspect its instructions and replies. Back returns to your place in the list. On a narrow window, use Open activity to bring up the same controls.

## Check workspace results

Independent work may run concurrently within capacity and workspace limits. A Sim task returns a short excerpt with a link to the workspace conversation. **Workspace execution finished** means the answer is available. Open it to see what ran and what remains. No formal verdict is issued. Choose Standard for [formal verification](../architecture/verification.md). A new Goal or a handoff requiring evidence uses Standard. Follow-ups keep the original policy.

For an open, ordinary goal with one workspace, the reply distinguishes failed checks, missing evidence and stale results. For a single work item, matching failure and summary notifications appear as one reply. Conflicting results stay visible. Select the workspace name for the original answer. Older summaries without a recorded reason show only that verification is incomplete. Archiving the session or workspace hides the link and the reason.

[Dispatch, context and closure](../architecture/coordination.md) · [If an item does not start](troubleshooting.md) · [Sol trial](../verification/stock-closure.md)
