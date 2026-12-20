---
status: current
reviewed: 2026-12-20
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

**Trace one change.** Click a file under a checkpoint to open that version of the diff. Switch between unified and side-by-side views, step between changes or expand folded lines. The checkpoint shortcut returns to the corresponding timeline entry. Checkpoints without changed files stay out of the file picker.

When switching from edited files or all changes to a checkpoint, Studio keeps the selected file if present. If the preview omits it, Studio checks the full list before falling back to the first file.

**Choose a safe next step.** Fork below a task's edited files to explore another direction. Before resuming, preview the checkpoint, check its source task, and reconcile pending or uncertain actions. External writes and current project files can outlive the recorded conversation.

For a web change, try the same flow at desktop and narrow widths. Verify the visible result after reload and keep the actual viewport with the evidence. A simulated viewport does not establish physical device compatibility.
