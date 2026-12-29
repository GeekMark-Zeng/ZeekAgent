---
status: current
reviewed: 2026-12-29
---

# Maintain the bilingual handbook

[简体中文](STRUCTURE.zh-CN.md) · [Handbook](README.md)

Start with the reader’s decision. For “Can Sim manage context?”, a user needs the controls for inspecting or clearing history, a developer needs the ownership rules for editable groups and a maintainer needs a way to verify those boundaries.

## Choose a home for the page

| Location | Reader’s question | Example |
| --- | --- | --- |
| Repository home and [handbook](README.md) | What does this project do and where do I start? | Choose a mode for a request |
| [guides](guides/studio-client.md) | Where do I act and how can I tell it worked? | [Inspect, compress or clear context](guides/context.md) |
| [architecture](architecture/system.md) | How does data move? Who decides? Which limits still apply? | [Context groups and capacity](architecture/context.md) |
| [overview](overview/project-structure.md) and [implementation](implementation/core-service/tool-contracts.md) | Where does the code live and which boundaries change? | Registering tools and access checks |
| [reference](reference/api/api-reference.md) | What are the exact inputs, outputs, events, bridge calls and dependencies? | [Operation catalog](reference/api/operations.md) |
| [verification](verification/README.md) | How do I reproduce a check? What did an earlier sample show? | [Time and usage](verification/metrics.md) |
| [roadmap](roadmap/decisions.md) | What was decided? When can we switch? | [Release and rollback](roadmap/core-service-rust-migration.md) |
| [archive](archive/INDEX.md) | Which earlier records still help audit a change? | Studio checks on earlier builds |

## Update a pair of pages

1. Pair English `topic.md` with Simplified Chinese `topic.zh-CN.md` in the same folder. Use one H1 per page and link to the other edition and localized handbook. Follow heading levels in order and leave paragraphs unwrapped.
2. Add status and review date to each page in `docs/`. Use `current` or `planned` for active pages. Reserve `historical` and `expired` for the archive. Give the actual review date and identify the build and measurement conditions of historical samples separately.
3. Lead with the steps and expected outcome. Use tables for decisions and Mermaid for interactions across components. Show real parameters, conditions and failure cases. Store screenshots in [assets](assets/) using example projects free of private data.
4. Check both editions against the implementation and tests. Match commands, field names, thresholds and verdicts. Distinguish defaults, optional capabilities and tested combinations. Separate live assignments, controlled replays and manually repaired copies.
5. Link new pages from the handbook and related chapters. Fix inbound references when removing obsolete guidance. Store test inputs with tests. Keep schemas, licenses and agent instructions in their native formats. Keep temporary logs and credentials out of the handbook.

Example front matter

~~~yaml
---
status: current
reviewed: 2026-12-29
---
~~~

## Generated files

- The [index generator](../tooling/codegen/documentation-index.mjs) writes `docs/INDEX*.md` and `docs/archive/INDEX*.md`. It groups pages by directory and reports title, status, review date and a SHA-256 prefix over LF-normalized content.
- The [contract generator](../tooling/codegen/generate-contracts.mjs) writes `reference/api/operations*.md` and `reference/api/api-models*.md`. Begin field changes with the [OpenAPI source and translation](reference/api/openapi/README.md). Refresh the index after generation.

## Before committing

Run the following from the repository root. Inspect the index diff, follow the link from the handbook and switch languages. Check navigation, anchors, diagrams, tables and code samples at narrow widths.

~~~powershell
npm run docs:index
npm run check:docs
git diff --check
~~~

Copy edits need no product tests. For index generator changes, run `npm run test:docs`. For contract or reference generator changes, run `npm run check:contracts` and `npm run test:contracts` and review the SDK for unintended changes.
