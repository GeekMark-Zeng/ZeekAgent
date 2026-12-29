---
status: current
reviewed: 2026-12-30
---

# Review a change

[简体中文](review.zh-CN.md) · [Handbook](../README.md)

Choose the two points in time first. Git workspace reflects the current checkout, edited files belong to one answer, and a checkpoint records one step. Their line counts can legitimately differ.

| Question | Open |
| --- | --- |
| What is uncommitted in this repository? | Changes → Git workspace |
| Which files did this task edit? | The task's final reply → edited files |
| What did one checkpoint record? | Changes → Recent task → By checkpoint |
| Which check blocked delivery? | Checkpoints → expand the recorded results |

![Side-by-side diff of the CSV import logic in import.mjs](../assets/diff.png)

## Trace an edit from the final answer

When you return to an inactive session, the timeline fetches the latest checkpoint list. A finished run or a recovery request also updates replay availability in the visible session.

**Trace one change.** Click a file under a checkpoint to open that version of the diff. Switch between unified and side-by-side views, step between changes or expand folded lines. The checkpoint shortcut returns to the corresponding timeline entry. Checkpoints without changed files stay out of the file picker.

**Read the line counts**　If the task created a three-line note, its delivery shows `+3 −0`. Editing the note later does not change that result. The [delivery reader](../../adapters/storage/native/src/execution/changes/delivery.rs) uses the recorded file versions. A dash means the count is unavailable, for example because a snapshot is missing, the content is binary or the comparison exceeds the size limit. It does not mean zero changes.

When switching from edited files or all changes to a checkpoint, Studio keeps the selected file if present. If the preview omits it, Studio checks the full list before falling back to the first file.

## Locate an incomplete check

Expand the checkpoint's recorded results. Start with a blocked or failed item and follow the associated file and test. Expand any remaining paths if needed. For example, after a passing API test and a later serializer edit, check whether the final version still has a matching run. See [evidence and revisions](../architecture/evidence.md).

**Reason blocked** and **Reason failed** come from issues saved by the verifier. **Recorded observation** preserves the author's own evidence. For example, a test can describe restarting a program while the service could not confirm which executable was launched. Open the test file at that checkpoint and compare its entry path with the command. Older records without a known issue show only the available observation.

API clients may set `include_reasons=true` when requesting blocked or failed items with `getCheckpointDetails`. The usual response omits `reasons`. A missing reason never implies the check passed.

## Continue, replay or fork?

| Action | Use it for | What to check |
| --- | --- | --- |
| Continue from checkpoint | Continue eligible interrupted work in the original run. | Use the latest confirmed checkpoint. Reconcile pending operations first. |
| Preview recovery | Start a separate run from an earlier step. | Wait for the session to become idle. Compare the changed paths and external effects before confirming. |
| Fork | Start a separate conversation at a selected message. | Open the action below that task’s edited files. |

Replaying a checkpoint uses the current files. To undo a local edit, use the project’s own version history. If files, permissions or the task generation change after preview, open a new preview. An unknown effect needs reconciliation before another attempt.

For a web change, try the same flow at desktop and narrow widths. Verify the visible result after reload and keep the actual viewport with the evidence. A simulated viewport does not establish physical device compatibility.

**Example.** To explore another design, fork the conversation and decide whether you need a separate directory. Check both the inherited message boundary and the file snapshot in the [fork preview](../../adapters/storage/native/src/conversations/forks/preview.rs). If no unique snapshot matches, the service does not silently select an earlier one. A workspace fork still refers to the same registered project directory. Keep a separate project backup. If you need a database back, use [profile recovery](recovery.md) to restore a backup.
