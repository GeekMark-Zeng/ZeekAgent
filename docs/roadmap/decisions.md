---
status: current
reviewed: 2026-12-29
---

# Scope decisions

[简体中文](decisions.zh-CN.md) · [Handbook](../README.md)

The 67 identifiers below preserve the decisions of 2026-12-16. Reopening a deferred or discarded item requires a new decision.

[5 implemented or evaluated](#implemented-or-evaluated) · [36 deferred](#deferred) · [26 discarded](#discarded)

This record preserves the agreed scope at that time. Check [execution modes](../architecture/execution.md), [coordination](../architecture/coordination.md) and the [verification guide](../verification/README.md) for current behavior.

## Implemented or evaluated

| ID | Decision |
| --- | --- |
| A06 | Isolate Qwen and QwQ dependencies |
| A07 | Update the Electron packaging chain |
| V01 | Repeat live mode comparisons |
| V03 | Ordinary and Goal repairs P3 and P4 |
| V04 | Held-out business regression |

- **A06 and A07** covered provider isolation and Windows packaging. See [provider setup](../guides/providers-and-models.md) and [dependencies](../reference/third-party.md) for the current implementation.
- **V01** closed both seven-workspace runs. Its two booking runs remained open.
- **V03** fixed six seeded defects per sample. External checks passed in 2/2 ordinary and 1/2 Goal samples. None of the original four runs delivered autonomously with a formal pass. Subsequent P4 touch and recovery replay passed 8/8.
- **V04** covered inventory and browser regressions. The later [inventory trials](../verification/stock.md) use separate samples.

## Deferred

[Execution and isolation](#execution-and-isolation) · [Coordination and channels](#coordination-and-channels) · [Extensions and interaction](#extensions-and-interaction) · [Architecture and dependencies](#architecture-and-dependencies) · [Verification and release](#verification-and-release)

### Execution and isolation

| ID | Decision |
| --- | --- |
| E03 | Nested development delegation |
| E05 | Local microVM isolation |
| E06 | Explicit external browser pairing |
| E07 | Precise process dependency tracking |
| E08 | Copy-on-write working copies |

### Coordination and channels

| ID | Decision |
| --- | --- |
| H01 | Read GitHub issues and changes |
| H02 | Subscribe to GitHub feedback |
| H03 | Messaging integrations |
| H04 | Publish to external services |
| H05 | Scheduled or proactive dispatch |
| H06 | Cross-device agents |
| H07 | Always-on system service |
| H08 | End-to-end sync |

### Extensions and interaction

| ID | Decision |
| --- | --- |
| P04 | Plugin discovery |
| P05 | Plugin update and rollback |
| P06 | Plugin dependency locks |
| P07 | Custom slash commands |
| P08 | In-process scripting extension host |
| P09 | Client extension panels |
| P10 | Media and document parsing |
| P12 | Standalone web or terminal UI |
| P14 | Automatic SDK updates |
| P15 | Public scripting SDK and platform-specific binary packages |

### Architecture and dependencies

| ID | Decision |
| --- | --- |
| A03 | Dedicated transport process |
| A04 | React Flow 13 assessment |
| A05 | Assessment of the former database library upgrade to 2.1, superseded by native storage |
| A08 | Additional working-copy backend |
| A09 | Interactive pending-change preview |

### Verification and release

| ID | Decision |
| --- | --- |
| V02 | Blind cross-model evaluation |
| V05 | 24-hour replay |
| V06 | Windows signing and distribution |
| V07 | macOS and Linux distribution |
| V08 | Container and browser matrix |
| V09 | Live provider and cloud identity matrix |
| V10 | Search, MCP and external sharing tests |
| V11 | Independent release sign-off |

## Discarded

<details>
<summary>Discarded proposals · 26</summary>

| ID | Decision |
| --- | --- |
| C01 | Compression comparison |
| C02 | Flag summary omissions |
| C03 | Summary detail preference |
| C04 | Predict input growth by tool |
| C05 | Precompute summaries |
| C06 | Code relationship index |
| C07 | Include index in model input |
| C08 | Infer hidden dependencies |
| C09 | Experimental incremental checkpoints |
| C10 | Model scores and recommendations |
| E01 | Workflow code nodes |
| E02 | Goal mode per workflow node |
| E04 | Interactive PTY |
| E09 | Automatic conflict merge |
| E10 | Adaptive provider concurrency |
| E11 | Automatic task-based model switches |
| E12 | Role template hub |
| P01 | Workflow template directory |
| P02 | Template dependency installation |
| P03 | Workflow publishing and moderation |
| P11 | IDE integration |
| P13 | Local model weight management |
| P16 | Visual state dependency graph |
| A01 | Consolidate remaining transaction adapters |
| A02 | Bulk deletion commit spikes |
| A10 | Learned duration estimates |

</details>
