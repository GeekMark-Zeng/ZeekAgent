---
status: current
reviewed: 2026-12-28
---

# Review a change

[简体中文](review.zh-CN.md) · [Handbook](../README.md)

![Side-by-side code review](../assets/diff.png)

| Question | Open |
| --- | --- |
| What is uncommitted in this repository? | Changes → Git workspace |
| Which files did this task edit? | The task's final reply → edited files |
| What did one checkpoint record? | Changes → Recent task → By checkpoint |
| Which check blocked delivery? | Checkpoints → expand the recorded results |

When you return to an inactive session, the timeline fetches the latest checkpoint list. A finished run or a recovery request also updates replay availability in the visible session.

**Trace one change.** Click a file under a checkpoint to open that version of the diff. Switch between unified and side-by-side views, step between changes or expand folded lines. The checkpoint shortcut returns to the corresponding timeline entry. Checkpoints without changed files stay out of the file picker.

**Read the line counts**　If the task created a three-line note, its delivery shows `+3 −0`. Editing the note later does not change that result. The [delivery reader](../../adapters/storage/native/src/execution/changes/delivery.rs) uses the recorded file versions. A dash means the count is unavailable, for example because a snapshot is missing, the content is binary or the comparison exceeds the size limit. It does not mean zero changes.

When switching from edited files or all changes to a checkpoint, Studio keeps the selected file if present. If the preview omits it, Studio checks the full list before falling back to the first file.

### Continue, replay or fork?

| Action | Use it for | What to check |
| --- | --- | --- |
| Continue from checkpoint | Continue eligible interrupted work in the original run. | Use the latest confirmed checkpoint. Reconcile pending operations first. |
| Preview recovery | Start a separate run from an earlier step. | Wait for the session to become idle. Compare the changed paths and external effects before confirming. |
| Fork | Start a separate conversation at a selected message. | Open the action below that task’s edited files. |

Replaying a checkpoint uses the current files. To undo a local edit, use the project’s own version history. If files, permissions or the task generation change after preview, open a new preview. An unknown effect needs reconciliation before another attempt.

For a web change, try the same flow at desktop and narrow widths. Verify the visible result after reload and keep the actual viewport with the evidence. A simulated viewport does not establish physical device compatibility.
