---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Verification report recovery (S83)

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../../design/architecture/agent-execution.md)为准。

## Observed failure

Read-only inspection of run `run_5735d16d9cfc44d887cb735dd7376f84` found that implementation completed, but the `builtin:tester` returned a 5,927-character Markdown document beginning with `## VerificationReport` instead of the required structured report. Its response had eight Markdown headings and no JSON report. The provider-native structured-output parser rejected it; the stored diagnostic was `model_structured_output_invalid`, with reason `invalid_response`.

This was a final report-format failure, not evidence that the implementation or previous tool results were lost. There was no recorded output-limit reason. A model profile advertising structured output, and a request using `ProviderStrategy(strict=True)`, do not guarantee that a compatible provider actually honors the schema.

Recorded execution metadata:

| Scope | Model calls | Cumulative model time | Tool calls | Cumulative tool time |
| --- | ---: | ---: | ---: | ---: |
| Main Build agent | 90 | 2,224.5 s | 105 | 88.6 s |
| Tester | 45 | 420.3 s | 61 | 57.6 s |

The run elapsed 2,945,109 ms, approximately 49 minutes 5 seconds. The tester invocation lasted approximately 8 minutes 56 seconds. These are observed durations for this run; cumulative request time and wall-clock time are different measurements. Context and intent completed, Plan was skipped, implementation completed, and verification failed. No real run was resumed, cancelled, or rewritten during this investigation.

## Recovery behavior

For configurations frozen with `file_tool_version >= 37`, verification specialists receive explicit instructions to return the structured `VerificationReport`. `VerificationOutputFormat` handles recoverable final-report format errors within the model-call boundary:

1. Preserve the original assignment, existing tool evidence, and rejected report as input data.
2. Make at most two additional formatting requests. Expose no business tools. When the model supports tool calling, expose only the schema's `VerificationReport` output tool; otherwise use the native provider schema.
3. Reject hallucinated execution-tool calls before they can reach graph tool dispatch.
4. Validate the corrected report with the complete Pydantic model, including relative unique paths and actionable findings for failed checks.

Formatting cannot change valid previously structured `status`, `summary`, `findings`, or `process_ids` fields. For a prose response without typed fields, the original text is retained and the repair is instructed to preserve its conclusions and limitations. Existing evidence validation remains mandatory: a formatted claim of passing tests does not count as a successful test without eligible real process receipts, and source/snapshot validation remains unchanged.

Formatting requests use the existing model dispatch path, retaining cancellation, run-state, context-budget, and capacity checks. Ordinary malformed business-tool calls retain their existing handling. Provider failures, permission failures, cancellation, and unrelated structured stages are not converted into formatting success.

If both formatting attempts fail, the child graph records this sanitized diagnostic:

```json
{
  "code": "verification_report_invalid",
  "severity": "error",
  "message": "Verification work is saved, but its report format remained invalid after two formatting retries. This check is unverified.",
  "details": {
    "reason": "invalid_report",
    "formatting_retries": 2
  }
}
```

The verification result is **blocked**, retains the child invocation ID, and follows the existing verification-incomplete decision flow. It is never silently marked passed. Formatting recovery does not restart the specialist or replay completed tools.

## Compatibility and verification

New configuration snapshots use version 37. Runs already frozen at version 36 or earlier preserve their prior execution behavior; this change does not migrate or restart them. Intent classification, background structured jobs, and unrelated workflow schemas retain their existing handling.

Eight new regression cases cover native and tool-based prose recovery, bounded exhaustion and stored diagnostics, frozen legacy behavior, preservation of failed findings, rejected execution-tool hallucinations, actual process-evidence requirements, and ordinary malformed-tool recovery. With the affected existing verification, diagnostic, and delegation tests, 34 distinct scoped cases passed. The delegation cancellation fixture now explicitly requests host escalation, matching the workspace-command semantics introduced earlier. Ruff and mypy for the three affected runtime modules passed. No full suite was run.

Implementation: `runtime/verification_output.py`, `runtime/delegation.py`, and `runtime/verification_stage.py`. Tests: `tests/runtime/test_verification_report_repair.py`, with affected existing verification and delegation coverage.

Reference: [LangChain structured-output error handling](https://docs.langchain.com/oss/python/langchain/structured-output#error-handling-strategies). The implementation uses bounded application-level recovery rather than an unbounded structured-tool retry loop.
