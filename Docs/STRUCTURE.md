---
status: current
reviewed: 2026-12-19
---

# Maintain the handbook

[简体中文](STRUCTURE.zh-CN.md) · [Handbook](README.md)

| Destination | Content |
| --- | --- |
| `guides/` | Procedures, prerequisites and checks |
| `architecture/` | Component boundaries and execution rules |
| `reference/` | API maintenance, generated reference, IPC and dependencies |
| `verification/` | How to reproduce checks and interpret samples |
| `roadmap/` | Decisions with stable identifiers |
| `assets/` | Reviewed screenshots with example data |

### Update a page

1. Pair `topic.md` in English with `topic.zh-CN.md` in Simplified Chinese in the same folder. Match scope and examples. Link directly to the other version and to the localized handbook.
2. Give each page one H1 and front matter with `status` and `reviewed`. Use `current` or `planned` for active pages and an ISO date. Keep only relevant supporting records under `archive/`.
3. Prefer a short example, diagram or decision table. Replace outdated instructions. Keep test inputs with tests and temporary logs out of published material.
4. Update machine sources first for generated pages. Regenerate and validate from the root.

~~~powershell
npm run docs:index
npm run check:docs
npm run check:contracts
~~~

Keep machine-readable schemas, legal texts and agent instruction files in their native format. Do not translate path segments, request keys or identifiers inside code examples.
