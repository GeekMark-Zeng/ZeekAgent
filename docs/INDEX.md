---
status: current
reviewed: 2026-12-30
---

# Documentation index

[简体中文](INDEX.zh-CN.md)

[Browse by task](README.md) · [Verification records](archive/INDEX.md)

Run `npm run docs:index` to regenerate. Digests use LF-normalized content.

## Start here

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [ZeekAgent handbook](README.md) | current | 2026-12-29 | c31d8e2e98d2 |
| [Maintain the bilingual handbook](STRUCTURE.md) | current | 2026-12-29 | 715b7977b3c9 |

## architecture

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [How context enters the next model request](architecture/context.md) | current | 2026-12-29 | b111ca229dbf |
| [How HyperAgent dispatches work and receives results](architecture/coordination.md) | current | 2026-12-29 | 35c6ea917d9b |
| [Inside CoreService](architecture/core-service-rust.md) | current | 2026-12-29 | d1fe5ef75864 |
| [Execution evidence, supplements and benchmark reuse](architecture/evidence.md) | current | 2026-12-30 | 62a0f6251cd4 |
| [How Standard, Goal and Sim run a task](architecture/execution.md) | current | 2026-12-29 | d474133fc5f3 |
| [How long-term memory reaches a turn](architecture/memory.md) | current | 2026-12-29 | ccfcde2e2653 |
| [The single-agent architecture of Sim](architecture/minimal.md) | current | 2026-12-30 | 7da8f308d4df |
| [Prompts and tools in one model request](architecture/model-input.md) | current | 2026-12-29 | a494df2a7bd8 |
| [Standard execution and Goal review](architecture/standard.md) | current | 2026-12-30 | 39fa05b21a80 |
| [System architecture and reading paths](architecture/system.md) | current | 2026-12-29 | 7c557b402c12 |
| [Tool access and isolation](architecture/tools.md) | current | 2026-12-29 | f7cc9cb35d58 |
| [What counts as verified?](architecture/verification.md) | current | 2026-12-29 | d4300c90b143 |

## guides

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Reuse a procedure](guides/automation.md) | current | 2026-12-29 | 6ff3e7bb5852 |
| [Inspect, compress or clear session context](guides/context.md) | current | 2026-12-29 | 71b8775aad51 |
| [Run CoreService separately](guides/core-service.md) | current | 2026-12-29 | f6b77ebd7ff6 |
| [Find data and logs](guides/development-artifacts.md) | current | 2026-12-29 | c50bcb94be11 |
| [Coordinate several workspaces](guides/hyperagent.md) | current | 2026-12-29 | 324a9b90198f |
| [Run an isolated MCP server in a Linux image](guides/mcp-container.md) | current | 2026-12-29 | a76fdd340abd |
| [Back up and recover native profiles](guides/native-recovery.md) | current | 2026-12-29 | 7aee91904810 |
| [Cutover, observation and rollback](guides/profile-cutover.md) | current | 2026-12-29 | f85e86ae38b3 |
| [Export an older profile and review a candidate offline](guides/profile-migration.md) | current | 2026-12-29 | acfb8923ed49 |
| [Connect a model](guides/providers-and-models.md) | current | 2026-12-29 | d64a0f72fa13 |
| [Protect and recover data](guides/recovery.md) | current | 2026-12-29 | 6a236ad51029 |
| [Review a change](guides/review.md) | current | 2026-12-30 | 39e1f92679a2 |
| [Your first workspace session](guides/studio-client.md) | current | 2026-12-29 | d472e92173cf |
| [Build and debug Studio](guides/studio-development.md) | current | 2026-12-29 | 18b0c8deb6c8 |
| [Troubleshoot startup and task execution](guides/troubleshooting.md) | current | 2026-12-29 | 92540732b9ec |

## implementation/core-service

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Register a tool safely](implementation/core-service/tool-contracts.md) | current | 2026-12-29 | f8156b747f57 |

## overview

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Repository map](overview/project-structure.md) | current | 2026-12-29 | ca8befa0f8a2 |

## reference

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Desktop bridge](reference/studio-ipc.md) | current | 2026-12-29 | 633ae45cd507 |
| [Dependencies and distribution](reference/third-party.md) | current | 2026-12-29 | e2db8464692c |

## reference/api

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Subscribe to events](reference/api/api-events.md) | current | 2026-12-29 | fb40680be1db |
| [Fields · 546 models](reference/api/api-models.md) | current | 2026-12-29 | b60e2eacbb5f |
| [CoreService HTTP API](reference/api/api-reference.md) | current | 2026-12-29 | e676adb8764e |
| [HTTP · 243 operations · 196 paths](reference/api/operations.md) | current | 2026-12-29 | 0573c741941a |

## reference/api/openapi

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Maintain OpenAPI](reference/api/openapi/README.md) | current | 2026-12-29 | c1087be3a0eb |

## roadmap

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [Release checks and rollback](roadmap/core-service-rust-migration.md) | current | 2026-12-29 | 12f9abf5f3b7 |
| [Scope decisions](roadmap/decisions.md) | current | 2026-12-29 | f76884062fa0 |

## verification

| Document | Status | Reviewed | SHA-256 |
|---|---|---|---|
| [One inventory task in Standard, Goal and Sim](verification/harness-runtime.md) | current | 2026-12-30 | 37f508251058 |
| [Compare two development runs](verification/metrics.md) | current | 2026-12-29 | e3abab3c0a5d |
| [Choose a verification path](verification/README.md) | current | 2026-12-30 | fefa90536ea6 |
| [Live comparison · meeting-room reservations](verification/results.md) | current | 2026-12-29 | 3dd2c4bffd83 |
| [CoreService compatibility record](verification/rust-port.md) | current | 2026-12-29 | e111813dc8fd |
| [Windows stability checks](verification/stability.md) | current | 2026-12-30 | bb7b97640bb1 |
| [Inventory retest with Astra in two modes and Sol as coordinator](verification/stock-astra.md) | current | 2026-12-29 | 95fe72773a0e |
| [Inventory retest with Astra Goal and Sol dispatch](verification/stock-closure.md) | current | 2026-12-30 | a4fbc026125f |
| [Multi-warehouse inventory trial](verification/stock.md) | current | 2026-12-29 | 96cf791d2f1b |
| [Reproduce Windows load and desktop latency](verification/workloads.md) | current | 2026-12-30 | 93a5224dfd9b |
