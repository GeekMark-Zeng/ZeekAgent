---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 历史提交与 BUG 修复索引

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回统一维护基线](2026-09-19-maintenance-baseline.md)

盘点日期：2026-09-19。基线：当前分支 `main`，HEAD `a8fd172`。
范围：当前 HEAD 可达的全部 **262 个提交**，2026-09-05 至 2026-09-19；盘点时 `git log --all` 同为 262 个提交。

## 如何使用

- 本文件保留完整提交入口，防止只看最近修复或只检索 `fix` 而遗漏历史。
- **49 条显式 fix 提交不等于 49 个 BUG。** 一个提交可能修复多个问题；功能提交也包含先复现后修复的分支。第二张表中的 feat/style/refactor 等记录也应检索。
- 提交标题保持 Git 原文。用 `git show <commit>` 查看实现、回归用例和同次文档；不需要切换分支或检出旧版本。
- 服务端症状、原因、验证与后续覆盖以 [CoreService 实施记录](../core-service/implementation.md)、[能力变更记录](../../overview/current-capabilities.md)、[兼容性记录](../../reference/api/breaking-changes.md) 为主要入口。
- 客户端症状、原因与验证以 [StudioClient 实施记录](../studio-client/implementation.md)、[测试记录](../studio-client/implementation.md)、[运行诊断](../../verification/studio-client/runtime-ui-diagnostics.md) 为主要入口。
- 本索引只记录已有证据，不表示本次重跑了历史测试、复现了每个故障，或所有现场问题均已修复。未提交、未记录、关联会话工具未返回的内容不能从标题推定。
- 这是固定基线快照。后续维护新增症状、根因、所属端、契约影响、回归测试和提交时，继续更新所属项目记录，并在统一维护基线登记跨端影响。

## 显式 BUG 修复提交（49 条，倒序）

| 提交 | 日期 | Git 原始标题 |
|---|---|---|
| `a8fd172` | 2026-09-19 | fix(studio): keep streaming conversations responsive and show agent activity |
| `a697530` | 2026-09-19 | fix(studio): surface failed conversation runs and diagnostics |
| `7ecad8c` | 2026-09-19 | fix(studio): resize the composer to fit message content |
| `cddea15` | 2026-09-19 | fix(studio): unlock session drafts after rejected creation |
| `0ea79ac` | 2026-09-19 | fix(core): prioritize first replies and generate session titles asynchronously |
| `28c1b34` | 2026-09-19 | fix(studio): surface workspace preparation failures and job recovery |
| `c85673c` | 2026-09-18 | fix(studio): adopt supplied brand mark and refresh executable icons |
| `d2a0b3a` | 2026-09-17 | fix(studio): clarify workflow actions and refine node editing |
| `0e13594` | 2026-09-17 | fix(studio): unify menus and audit distinct action icons |
| `b1a6cdc` | 2026-09-17 | fix(studio): refine compact tab controls and contextual icons |
| `95f535c` | 2026-09-17 | fix(studio): align tab controls and add panel icons |
| `d769eae` | 2026-09-17 | fix(studio): keep hidden tab menus above panel content |
| `0425c94` | 2026-09-16 | fix(studio): stabilize contract checks and runtime resource rebuilds |
| `6157509` | 2026-09-16 | fix(core): pin dependency installer for version-shaped extras |
| `7c39107` | 2026-09-14 | fix(core): preserve unsigned Windows command exit statuses |
| `ea95ab9` | 2026-09-14 | fix(core): serialize local writes and reconcile release validation |
| `a164439` | 2026-09-14 | fix(core): enforce frozen permissions for MCP container startup |
| `f8b2412` | 2026-09-14 | fix(core): align agent tool catalog with implemented tools |
| `ef32fd2` | 2026-09-14 | fix(studio): expand workflow canvas to available height |
| `1a4dda9` | 2026-09-13 | fix(studio): preserve workflow node measurements while dragging |
| `873249c` | 2026-09-13 | fix(studio): keep the desktop shell within the viewport |
| `cde6732` | 2026-09-13 | fix(studio): align provider contracts with CoreService rc.52 |
| `f802ac5` | 2026-09-13 | fix(studio): align workspace badge and document model limits |
| `21e7e51` | 2026-09-13 | fix(studio): accept API keys when creating providers |
| `b9a9856` | 2026-09-13 | fix(core): verify external file evidence and command snapshots |
| `f53d389` | 2026-09-12 | fix(studio): improve workspace onboarding and session dialogs |
| `1d7518f` | 2026-09-11 | fix(core): verify file receipts and preserve missing snapshot boundaries |
| `df7925b` | 2026-09-11 | fix(core): validate apply and process reconciliation results |
| `6e1164a` | 2026-09-11 | fix(core): validate MCP receipts and preserve interrupt recovery |
| `72dec68` | 2026-09-11 | fix(core): expose permission settings and enforce dynamic tool boundaries |
| `04f0de8` | 2026-09-11 | fix(core): validate reconciliation receipts before committing success |
| `ff881c4` | 2026-09-11 | fix(core): persist tool argument streams and settle shutdown boundaries |
| `2615b1b` | 2026-09-10 | fix(core): align API field boundaries and transport metadata |
| `24f4acb` | 2026-09-10 | fix(core): align API invocation contracts and MCP session filtering |
| `2d28f5b` | 2026-09-10 | fix(core): preserve context provenance across model capability changes |
| `f828715` | 2026-09-10 | fix(core): load descendant instructions before directory deletion |
| `b69925d` | 2026-09-10 | fix(core): summarize historical images through source references |
| `db12293` | 2026-09-10 | fix(core): restore MCP results in context pins and replay previews |
| `d9973e1` | 2026-09-09 | fix(core): bound expanded workflow size before compilation |
| `c468244` | 2026-09-09 | fix(core): preserve root workflow results in conversation projections |
| `c9270da` | 2026-09-09 | fix(core): recover MCP questions from confirmed interrupts |
| `17f1118` | 2026-09-08 | fix(core): retain approval references in background job snapshots |
| `1839d90` | 2026-09-08 | fix(core): allow exact inherited artifact reads in forked sessions |
| `bd3bc83` | 2026-09-08 | fix(core): reject writable specialists during Plan admission |
| `ecd5677` | 2026-09-08 | fix(core): start Windows process guards with the base interpreter |
| `222baf6` | 2026-09-08 | fix(core): restore process receipts and resume undispatched commands |
| `98738c1` | 2026-09-08 | fix(core): reconcile interrupted execution and isolate blocked continuations |
| `a3bfb46` | 2026-09-06 | fix(core): preserve steering order and image input detail |
| `61b21df` | 2026-09-06 | fix(core): stabilize run timing and queue order across clock changes |

## 其余历史提交（213 条，倒序）

包含功能内嵌修复、兼容适配、样式反馈、重构、文档和发布验收；不将每条都标成 BUG。

| 提交 | 日期 | Git 原始标题 |
|---|---|---|
| `6d03c78` | 2026-09-19 | style(studio): improve model card spacing |
| `233ec5c` | 2026-09-19 | feat(studio): adapt resource lifecycle to CoreService rc70 |
| `e805cef` | 2026-09-19 | feat(core): add workspace archive and durable session deletion |
| `7b837ad` | 2026-09-19 | style(studio): separate workspace overview from folder entries |
| `a76561c` | 2026-09-19 | feat(studio): add session archive actions and workspace availability |
| `3ee5a73` | 2026-09-19 | feat(studio): follow asynchronous session titles in rc69 |
| `95c90b5` | 2026-09-19 | feat(studio): migrate session starts to CoreService rc68 |
| `86f56ce` | 2026-09-19 | docs(core): record session-start contract verification |
| `252bf8b` | 2026-09-19 | feat(core)!: create titled sessions from first messages |
| `b2a9b59` | 2026-09-18 | feat(studio): start conversations on first send and align user messages |
| `8e03924` | 2026-09-18 | style(studio): unify workspace picker with rounded selection menus |
| `f670ac5` | 2026-09-17 | feat(studio): support node renaming resizable inspectors and JSON highlighting |
| `159a46f` | 2026-09-17 | style(studio): introduce ZeekAgent brand mark and session navigation icon |
| `5d6cba6` | 2026-09-17 | style(studio): refine hidden tab menu appearance |
| `0c5bac7` | 2026-09-16 | chore(repo): ignore package caches and preserve local build artifacts |
| `9d0c788` | 2026-09-16 | feat(studio): support rc2 coding skills and context diagnostics |
| `2951af9` | 2026-09-16 | release(core): validate coding context enhancement candidate |
| `4b343e2` | 2026-09-16 | feat(core): add reproducible coding evaluation harness |
| `e9ee831` | 2026-09-16 | feat(core): ship progressive coding skills |
| `baff78f` | 2026-09-16 | feat(core): inject bounded authorized project context |
| `5510324` | 2026-09-16 | feat(core): add versioned coding guidance for built-in agents |
| `92c7096` | 2026-09-16 | docs(core): format context diagnostics and link enhancement plan |
| `ca70a1d` | 2026-09-16 | feat(core): expose observed model input token breakdown |
| `78a152b` | 2026-09-16 | feat(studio): adapt providers and cloud identities to CoreService rc.67 |
| `ce6f315` | 2026-09-16 | docs(core): close release verification and acceptance records |
| `6fc8a91` | 2026-09-16 | chore(core): prepare release candidate and acceptance handoff |
| `9419c4d` | 2026-09-16 | feat(core): complete native cloud identity authentication |
| `fbd6c54` | 2026-09-16 | feat(core): add frozen Kalibr and SpendGuard model delegation |
| `9abceda` | 2026-09-16 | feat(core): add Apple local model adapter and Mac acceptance guide |
| `597d999` | 2026-09-16 | feat(core): add native OCI inference and isolated SDK signing |
| `1ab6a2e` | 2026-09-16 | feat(core): add native Watsonx inference and scoped IAM authentication |
| `f42aa8f` | 2026-09-16 | feat(core): support explicit hash-locked SDK source builds |
| `1822a90` | 2026-09-16 | feat(core): add owned native Bedrock Converse streaming |
| `281befe` | 2026-09-16 | feat(core): add scoped Vertex Gemini and Anthropic inference |
| `b152e27` | 2026-09-16 | feat(core): add native Kinetica SQLAssist generation |
| `7a3b130` | 2026-09-16 | feat(core): add owned RunPod job polling and cancellation |
| `5ea52fa` | 2026-09-16 | feat(core): add native Contextual Generate protocol |
| `b7c5b17` | 2026-09-16 | feat(core): add explicit Abso routing and complete-response adapter |
| `1e4e79d` | 2026-09-16 | feat(core): add explicit Databricks serving endpoint integration |
| `2a00cca` | 2026-09-16 | feat(core): integrate current Azure AI alias with owned OpenAI clients |
| `0655a26` | 2026-09-16 | feat(core): add native SeekrFlow chat and model discovery |
| `81b6a0b` | 2026-09-16 | feat(core): add Diffbot RAG chat with complete stream projection |
| `e872f00` | 2026-09-15 | feat(core): add owned native Xinference client transport |
| `2ed882f` | 2026-09-15 | feat(core): preserve PredictionGuard multimodal chat and usage |
| `f15069f` | 2026-09-15 | feat(core): integrate native KServe and Parallel chat builders |
| `8176428` | 2026-09-15 | feat(core): add native AlephantAI gateway integration |
| `28d8e22` | 2026-09-15 | feat(core): add native Gradient inference and reject failed streams |
| `f6e9bcd` | 2026-09-15 | feat(core): discover official Cloudflare account models |
| `d2d6386` | 2026-09-15 | feat(core): add account-scoped Cloudflare Workers AI support |
| `144cf96` | 2026-09-15 | feat(core): complete native Pipeshift SDK request handling |
| `47db6a8` | 2026-09-15 | feat(core): add native AI21 Studio SDK support |
| `be76df2` | 2026-09-15 | feat(core): bridge synchronous SDK HTTP through the owner loop |
| `8c81963` | 2026-09-15 | feat(core): add native Cohere V2 protocol support |
| `3a7d1a4` | 2026-09-15 | feat(core): add scoped native LiteLLM support |
| `3ae44d8` | 2026-09-15 | feat(core): add native Hugging Face endpoint support |
| `cc81cf0` | 2026-09-14 | feat(core): add native Writer and Yutori adapters |
| `6263384` | 2026-09-14 | feat(core): add native Interfaze streaming support |
| `1b9ddb8` | 2026-09-14 | feat(core): add typed Shroud gateway authentication |
| `2aace2c` | 2026-09-14 | feat(core): add isolated native ModelScope chat support |
| `a9af902` | 2026-09-14 | feat(core): resolve SDK hash plans on the target host |
| `f91ab01` | 2026-09-14 | feat(core): add native Azure OpenAI deployment routing |
| `51c42da` | 2026-09-14 | feat(core): add Apertis Nova and Sarvam native clients |
| `8be9fab` | 2026-09-14 | feat(core): add ten native community SDK providers |
| `04b8152` | 2026-09-14 | feat(core): add community providers and legacy SDK compatibility |
| `8cabb15` | 2026-09-14 | feat(core): add brokered NVIDIA SDK integration |
| `b24161e` | 2026-09-14 | feat(core): add Mistral Baseten and ClovaX SDK adapters |
| `7d7ab79` | 2026-09-14 | feat(core): add Cerebras Nebius SambaNova and Upstage SDK adapters |
| `3577bb1` | 2026-09-14 | feat(core): add Fireworks Together xAI and Perplexity SDK adapters |
| `10b7bde` | 2026-09-14 | feat(core): add explicit agent memory writing tool |
| `8bc2e27` | 2026-09-13 | feat(studio): add persistent dockable conversation panels |
| `1ed3d82` | 2026-09-13 | feat(studio): connect builtin providers and manage SDK runtimes |
| `e6b8916` | 2026-09-13 | feat(core): adapt common native providers and record capability changes |
| `e4dd89e` | 2026-09-13 | docs(core): inventory current capabilities APIs and builtin providers |
| `f9f7105` | 2026-09-13 | feat(core): run native DeepSeek in a locked SDK environment |
| `1b1955f` | 2026-09-13 | feat(core): expose builtin provider catalog and managed protocol selections |
| `d3d73e9` | 2026-09-13 | feat(studio): move model controls into the composer |
| `6470164` | 2026-09-13 | feat(studio): configure context windows and reasoning effort |
| `76c86fa` | 2026-09-13 | feat(core): configure reasoning effort and honor model capabilities |
| `bacf098` | 2026-09-13 | feat(core): configure shared model context windows |
| `994f1b7` | 2026-09-12 | feat(studio): integrate window controls into the content header |
| `3c24c16` | 2026-09-12 | feat(studio): bundle and manage CoreService sidecar |
| `977b8b7` | 2026-09-12 | docs(studio): explain running debugging and service lifecycle |
| `de3290a` | 2026-09-12 | feat(studio): finish desktop validation and remove prototype |
| `8172cb9` | 2026-09-12 | feat(studio): complete reviewed operations and resource management |
| `0c7da35` | 2026-09-12 | feat(studio): implement workflow canvas and native debugging |
| `736ebc8` | 2026-09-12 | feat(studio): implement provider models and complete settings |
| `6fbda4f` | 2026-09-12 | feat(studio): connect conversations streaming and review workflows |
| `ba6ad52` | 2026-09-12 | feat(studio): migrate approved shell and service resource foundation |
| `dc2e272` | 2026-09-12 | feat(studio): implement Rust transport and Tauri Channel bridge |
| `78b654f` | 2026-09-12 | docs(studio): establish architecture and CoreService contract baseline |
| `1caad61` | 2026-09-10 | feat(core): add guarded offline database restoration |
| `48e1eca` | 2026-09-10 | docs(core): clarify remaining restore and delivery work |
| `3d4ce7e` | 2026-09-10 | feat(core): journal authorized external file mutations |
| `9b4c794` | 2026-09-10 | feat(core): stream large manual compression previews from frozen sources |
| `ddd1d8b` | 2026-09-10 | feat(core): delete working-copy directories with durable snapshots |
| `be962e3` | 2026-09-10 | feat(core): authorize scoped external file reads |
| `8aafb3d` | 2026-09-10 | feat(core): retain checkpoints with recovery dependency protection |
| `becebd4` | 2026-09-10 | feat(core): preflight large histories and settle checkpoint transactions |
| `3459169` | 2026-09-10 | feat(core): apply manual compression at live model boundaries |
| `f7217c1` | 2026-09-10 | feat(core): add resumable scoped memory index rebuild jobs |
| `c03d317` | 2026-09-10 | feat(core): add reviewed container network egress |
| `d6c4003` | 2026-09-10 | feat(core): prune stale semantic projections in background maintenance |
| `a8692ae` | 2026-09-10 | feat(core): replace outdated memory facts with durable source checks |
| `613ce2c` | 2026-09-10 | feat(core): run session MCP servers in isolated containers |
| `28fe36f` | 2026-09-09 | feat(core): replay workflow checkpoints on independent native branches |
| `f5a561c` | 2026-09-09 | feat(core): freeze workflow skill definitions and resource contents |
| `e2adbaf` | 2026-09-09 | feat(core): add reviewed native Git mutation tools |
| `a44dc2d` | 2026-09-09 | feat(core): run frozen workflows inside native agent tool calls |
| `24ead28` | 2026-09-09 | feat(core): request MCP session connections on first tool use |
| `3a0f75a` | 2026-09-09 | build(core): ship verified cross-platform ripgrep assets |
| `5aad68f` | 2026-09-09 | feat(core): refresh MCP catalogs from native change notifications |
| `8591b2f` | 2026-09-09 | feat(core): reserve versioned developer extension registration API |
| `e220e1f` | 2026-09-09 | feat(core): enable frozen workflow agent delegation |
| `7e32d52` | 2026-09-09 | feat(core): apply workflow guidance at native model boundaries |
| `9d9068a` | 2026-09-09 | feat(core): resume edited tool approvals with fresh effect identities |
| `bbbe0bd` | 2026-09-09 | feat(core): import portable workspace data with resumable history publication |
| `d73d3c8` | 2026-09-09 | feat(core): export frozen portable workspace bundles |
| `903c3fc` | 2026-09-09 | feat(core): execute explicit Git jobs with durable review and recovery |
| `9456089` | 2026-09-09 | feat(core): install reviewed packages and manage plugin resources |
| `5428789` | 2026-09-09 | feat(core): validate and capture declarative plugin package sources |
| `fdd2150` | 2026-09-09 | feat(core): implement built-in commands and scoped completion catalogs |
| `1a88c46` | 2026-09-09 | feat(core): expose persistent manual context compression previews |
| `a4a3e80` | 2026-09-09 | feat(core): reuse verified native summaries across conversation runs |
| `569daeb` | 2026-09-09 | feat(core): explicitly retry terminal runs on fresh execution threads |
| `9534236` | 2026-09-09 | feat(core): manage versioned service and workspace settings |
| `31372be` | 2026-09-09 | feat(core): infer validated workflow drafts from frozen conversations |
| `a2d0a7f` | 2026-09-09 | feat(core): publish native workflow node events and reconcile progress |
| `fe1c178` | 2026-09-09 | feat(core): add durable native workflow debugging and state edits |
| `22077c2` | 2026-09-09 | feat(core): run immutable workflows with durable questions and recovery |
| `bfa710d` | 2026-09-09 | feat(core): publish immutable workflow versions and validation APIs |
| `cddca44` | 2026-09-09 | feat(core): bind managed MCP and runtime capabilities into workflows |
| `28e8e8e` | 2026-09-09 | feat(core): execute typed workflow agents through the native runner |
| `fb95402` | 2026-09-09 | feat(core): persist immutable workflow compilation snapshots |
| `1debb0f` | 2026-09-09 | feat(core): manage versioned workflow source resources |
| `e342cef` | 2026-09-09 | feat(core): resolve immutable workflow resource dependencies |
| `b38eb44` | 2026-09-09 | feat(core): compile durable workflows with native LangGraph execution |
| `293f0ca` | 2026-09-09 | feat(core): validate workflow binding types and execution paths |
| `ee5ea15` | 2026-09-09 | test(core): verify native SSE lifecycle and OAuth over loopback |
| `fec7883` | 2026-09-09 | feat(core): complete managed MCP OAuth authorization and refresh |
| `1dac948` | 2026-09-09 | feat(core): persist native OAuth credentials with safe rotation |
| `edb18d2` | 2026-09-09 | feat(core): run managed MCP tools with durable elicitation rounds |
| `515baf6` | 2026-09-08 | feat(core): persist approved MCP connections and versioned tool catalogs |
| `f4a91f1` | 2026-09-08 | feat(core): build native MCP transports with live credential checks |
| `dfeab2f` | 2026-09-08 | feat(core): suspend background jobs for durable review decisions |
| `82431c3` | 2026-09-08 | feat(core): manage recoverable MCP server configuration resources |
| `4ae0cbb` | 2026-09-08 | feat(core): own native MCP connection and invocation lifecycles |
| `be15e21` | 2026-09-08 | feat(core): activate skills and scoped instructions in native agent runs |
| `dc7e36a` | 2026-09-08 | feat(core): add layered skill resources and recoverable management |
| `7d1fe7f` | 2026-09-08 | feat(core): persist incremental memory extraction and source suppression |
| `f7d18ed` | 2026-09-08 | feat(core): retrieve semantic memories through the native SQLite Store |
| `b3a8938` | 2026-09-08 | feat(core): run native context summaries and preserve complete tool artifacts |
| `30e2267` | 2026-09-08 | feat(core): add versioned pins and future-epoch context clearing |
| `f5f3d63` | 2026-09-08 | feat(core): replay retained checkpoints with frozen impact previews |
| `fae2777` | 2026-09-08 | feat(core): fork frozen history into isolated snapshot-backed sessions |
| `c0f72cd` | 2026-09-08 | feat(core): verify changes with durable evidence and bounded native repairs |
| `b009e6c` | 2026-09-08 | feat(core): route structured intent through native planning stages |
| `146058d` | 2026-09-08 | feat(core): enforce user-directed specialist routing and image boundaries |
| `2bd374b` | 2026-09-08 | feat(core): execute native specialists with durable delegation and parent limits |
| `6ff3281` | 2026-09-08 | style(core): preserve compact OpenAPI distribution formatting |
| `f95a8d0` | 2026-09-08 | feat(core): bind custom main agents and enforce live permission ceilings |
| `a576ddc` | 2026-09-08 | feat(core): manage layered agent definitions and durable source versions |
| `7591ed9` | 2026-09-08 | feat(core): add local Linux container execution and installer diagnostics |
| `2571939` | 2026-09-08 | feat(core): add reviewed web tools and complete output artifacts |
| `5151dcd` | 2026-09-08 | feat(core): add managed native shell execution and process APIs |
| `b9333be` | 2026-09-08 | feat(core): resume reviewed file operations through native interrupts |
| `7591222` | 2026-09-08 | feat(core): resume native checkpoints and persist human questions |
| `efb4577` | 2026-09-08 | feat(core): pause model runs that exceed declared input limits |
| `02ac243` | 2026-09-07 | feat(core): add isolated read-only Git tools for session copies |
| `116b030` | 2026-09-07 | feat(core): support bounded binary file reads and writes |
| `d5b1c56` | 2026-09-07 | feat(core): add bounded ripgrep content search |
| `14057be` | 2026-09-07 | docs(core): translate API reference descriptions into Chinese |
| `1c50819` | 2026-09-07 | feat(core): journal file mutations with controlled snapshots |
| `c05527c` | 2026-09-07 | feat(core): execute native read-only tools with durable permission checks |
| `463f981` | 2026-09-07 | feat(core): review and apply immutable changesets with recoverable effects |
| `2f50de5` | 2026-09-07 | feat(core): prepare durable isolated working copies for sessions |
| `463f919` | 2026-09-07 | feat(core): add immutable file snapshot content manifests |
| `e5cc062` | 2026-09-07 | feat(core): inject scoped memories and record model input provenance |
| `73acd79` | 2026-09-06 | feat(core): export and share frozen conversations with recoverable jobs |
| `d37fc31` | 2026-09-06 | feat(core): evaluate permission ceilings and workspace file scope |
| `0f03c51` | 2026-09-06 | feat(core): persist approvals and revocable exact grants |
| `154299a` | 2026-09-06 | feat(core): enforce confirmed workflow state and condition rules |
| `06dc121` | 2026-09-06 | feat(core): apply confirmed decisions and expose scoped memory lists |
| `ce63adb` | 2026-09-06 | feat(core): parse and convert declarative workflow drafts |
| `192d616` | 2026-09-06 | feat(core): journal operations and reconcile unknown effects |
| `5c56080` | 2026-09-06 | feat(core): persist native memories with recoverable keyword indexing |
| `5ac8e42` | 2026-09-06 | feat(core): execute independent native embedding probes |
| `c8ea6e6` | 2026-09-06 | feat(core): persist artifacts and execute native image inputs |
| `f043099` | 2026-09-06 | feat(core): discover provider models without guessing capabilities |
| `740a073` | 2026-09-06 | feat(core): execute durable provider connection probes |
| `2e66bf0` | 2026-09-06 | feat(core): run native model fallbacks with explicit attempt attribution |
| `44a7c47` | 2026-09-06 | feat(core): persist background jobs with exclusive dispatch and recovery |
| `099ad62` | 2026-09-06 | feat(core): manage provider sources and explicit workspace activation |
| `b5941a2` | 2026-09-06 | feat(core): journal atomic configuration file changes for recovery |
| `060d3e1` | 2026-09-06 | feat(core): run persistent conversations with background graph execution |
| `34c20ae` | 2026-09-06 | feat(core): prepare scoped and compatible model conversation input |
| `7193522` | 2026-09-06 | refactor(core): defer token and cost hard budgets to v2 |
| `59fd78f` | 2026-09-06 | feat(core): bridge native graph streams with durable model lifecycle |
| `ca524d8` | 2026-09-06 | feat(core): persist execution attempts and streamed message history |
| `15fda7c` | 2026-09-06 | feat(core): freeze effective model and limits at turn admission |
| `52dcdfc` | 2026-09-06 | feat(core): add native model adapters and explicit model selection |
| `0a0436f` | 2026-09-06 | feat(core): recover durable run questions and inputs from snapshots |
| `5f897c5` | 2026-09-06 | feat(core): expose reconnectable event streams and run snapshots |
| `6289081` | 2026-09-06 | feat(core): add scoped encrypted credentials and environment references |
| `f8d8bac` | 2026-09-06 | feat(core): persist run scheduling and safe-boundary inputs |
| `ab45cff` | 2026-09-06 | feat(core): add durable event replay and bounded SSE transport |
| `37d5b01` | 2026-09-06 | feat(core): persist workspaces sessions and searchable history |
| `60a566f` | 2026-09-06 | feat(core): add transactional storage and safe database upgrades |
| `fae3377` | 2026-09-06 | feat(core): add local FastAPI service and transport boundaries |
| `d3b5cc4` | 2026-09-06 | build(core): establish pinned Python and LangGraph foundation |
| `c0897ff` | 2026-09-06 | docs(core): record implementation plan and authorization |
| `8b526a7` | 2026-09-06 | docs: add core service design and API specifications |
| `8130b81` | 2026-09-05 | docs: update pre-design.md |
| `d8a96a5` | 2026-09-05 | Initial commit |

## 功能提交内的修复补充

以下按实施记录和提交归属整理，覆盖容易被 `fix` 标题筛选漏掉的回归；不把功能本身视为 BUG。精确测试、先失败后修复过程及当时限制继续以原记录为准。

### CoreService

主要证据：[实施记录](../core-service/implementation.md)、[rc2 验收](../releases/core-service/rc2.md)及各 SDK 专项文档。

| 问题域 | 提交与具体修复 |
|---|---|
| 基础 HTTP / 契约 | fae3377：内部 500 缺 CORS；37d5b01：公共摘要缺 sha256 前缀、子路由漏能力目录；ce63adb：false 被当作 Literal[0]；9534236：工作区设置读取错误底表字段 |
| 调度 / 输入 / 预算 | f8d8bac：取消后 pending 输入遗留；ca524d8：计时顺序和未知币种费用；34c20ae：图片展开绕过输入总量限制；060d3e1：busy 拒绝忽略队列、关机监视互等、暂停取消不释放槽、幂等头遗漏、全局并发配置未加载 |
| 模型 / Provider 冻结 | 52dcdfc：YAML 别名、环境认证、用量和权限重试边界；099ad62：模型目录变化误废已接受 Run、旧定义覆盖外部编辑；2e66bf0：瞬时错误应暂停却终结、本地存储重试重复调用模型；740a073：待执行 Job 缺 Provider 删除保护 |
| 记忆与审批 | 5c56080：空来源摘要抑制无关记忆；192d616：unknown Job 重启被自动重派；0f03c51：未决审批 Run 被成功结束、Job 审批误要求 Run 归属；e5cc062：Store 错误直接 500、检索期间新引导未进入模型输入、Context 取消遗留 running Attempt |
| 工作副本与审核 | 2f50de5：Windows 目录身份、旧归档会话恢复漏副本、恢复使用已被替换的原目录；463f981：原目录替换未按整批冲突处理、成功回执取消遗留 running Operation |
| 文件 / 搜索 / Git 读取 | c05527c：.git. 路径别名、工具来源与 Context 遗漏；1c50819：Operation 已领取但返回丢失的取消窗口、去重 Artifact 沿用其他路径名称；d5b1c56：当前目录程序遮蔽 PATH；02ac243：空提交被日志过滤、长路径 HEAD 被当普通文件 |
| Shell / Agent / 子 Agent | 5151dcd：竞争文件写把已知进程判 unknown、取消清理顺序；a576ddc：继承序列化版本/Schema、显式禁用丢失、无效高层来源回退意外启用；2bd374b：在途子模型删除保护、取消续跑误用旧审批、退出前消息未持久化丢工具归属；c0f72cd：ToolStrategy 确认消息与用户结束回答遗漏 |
| 分叉与上下文 | fae2777：预览后新的父文件边界泄入分叉；f5f3d63：父取消后子调用仍 running；30e2267：旧 Run 写入新 epoch、分叉未闭合 pin 组无法读取；b3a8938：轮次重排和工具组归属；7d1fe7f：备用模型窗口误限主模型、二次截断损坏 JSON/页边界、旧 checkpoint 完整产物恢复 |
| Skill / Plugin | dc7e36a：外部编辑永久占住写入槽；82431c3：use_skill 有效目录漏注册；9456089：Windows 身份缓存、安装失败却提前可见 Skill、链接校验前建目录、移除 MCP 后清理仍读已删除服务 |
| MCP / OAuth | dfeab2f：stdio keep_alive 泄漏、构造失败导致启动一直等待；515baf6：关闭时重复抛原连接异常；edb18d2：elicitation Schema 本地引用根作用域；fec7883：内部幂等键过长、仅改名却取消授权、删除漏保护待授权依赖 |
| 工作流定义与版本 | b38eb44：源文档变动污染已编译图、未声明 State 字段被接受；e342cef：可省略字段写 null 后无法恢复版本、目录变化污染依赖快照；1debb0f：幂等表接入错误、改名覆盖损坏或未完成的用户源文件 |
| 工作流运行与调试 | 28e8e8e：非法结构化输出未进入错误策略；a2d0a7f：过早公开 paused 使单步与旧 continuation 竞争；31372be：嵌套 Job 丢 from/$defs 别名；a44dc2d：嵌套事件命名空间过滤和回答恢复；28fe36f：Replay Context 漏源 checkpoint 审计 |
| Git 写入 / 容器 | 903c3fc：副本 commit 后 index 不刷新、空仓库生成空 commit；e2adbaf：commit 生效但回执写失败时 Run 误完成、恢复重复 HEAD 风险；613ce2c：MCP 结果分叉预览加载器遗漏、持久可写连接仍在时发布精确快照；c03d317：正常容器结束的代理 EOF 被误判失败 |
| 数据库 | becebd4：Saver 取消提交遗留锁、业务连接池锁失败；1caad61：Windows 离线恢复的文件刷新模式 |
| 原生 SDK 共通 / 首批 | f9f7105：握手提前等关闭、缓存响应重复读取、限流子类丢分类、非 JSON ToolMessage.artifact 阻断调用；7d7ab79：Perplexity 工具续轮、公开 reasoning 和图片/客户端适配；b24161e：Mistral 错误分类、ClovaX reasoning；8cabb15：NVIDIA 图片格式、工具续轮元数据和缺失用量被补零 |
| 原生 SDK 兼容 | 04b8152、8be9fab：旧 LangChain 消息/客户端与公开 reasoning 适配；a9af902：Windows 子进程平台架构为空；f91ab01：Azure 认证互斥、旧 API 日期不支持 store；3ae44d8：Hugging Face 重复 enter、嵌套 thinking 和未读错误响应体 |
| 原生 SDK 流和字段 | e872f00：Xinference ResponseNotRead 覆盖 HTTP 分类；28d8e22：Gradient 错误流/空响应被判成功；8c81963：Cohere 工具转换；144cf96：Pipeshift 布尔 token 被当作 1；d2d6386：Cloudflare 查询参数边界；2a00cca：Azure AI 结构化流；0655a26：SeekrFlow 历史/工具丢失、分片误作完整 SSE 行 |
| 评测 / 首轮 / 删除 | 2951af9：假布尔成功标记、空报告、未完成 Run 冒成功、缺文件副本仍派模型、特殊文件读取边界；252bf8b：标题调用远程 tracing 和 Unicode 换行；e805cef：工作区 Job 的未知 Operation 未阻止删除 |

供应商适配问题以当时固定版本、配置与测试证据为范围，不推断为供应商所有服务或模型的普遍缺陷。

### StudioClient

主要证据：[实施记录](../studio-client/implementation.md)、[测试记录](../studio-client/implementation.md)、[构建核验](../../verification/studio-client/main-build-verification.md)及[运行诊断](../../verification/studio-client/runtime-ui-diagnostics.md)。

| 问题域 | 提交与具体修复 |
|---|---|
| Schema / 表单 | ba6ad52、736ebc8、de3290a：allOf/oneOf 合并丢本体属性；显式 null、条件必填、无效 JSON 沿用旧值；模型空格去重；外部选中值与未完成草稿；多行 Agent 指令与真实 diff hunk 行号 |
| 版本 / 连接隔离 | 6fbda4f、736ebc8、8172cb9：旧 ETag/迟到读取覆盖、旧审批复活；编辑模型冻结原 Provider 版本；离开页面仍轮询；切换连接后的迟到响应污染 |
| SSE / 快照 / 恢复 | dc2e272、6fbda4f、0c7da35、8172cb9：cursor 与 event_id 区分、UTF-8/CRLF 分片、多行事件、去重和失败前缀；工具参数重写；410 冻结快照恢复；Job/Process/checkpoint 版本及代次绑定，对象属性顺序不影响身份 |
| Sidecar 生命周期 | 3c24c16：Git 子进程继承控制 stdin 导致超时；启动失败后关闭阻塞管道死锁；私有不可继承控制描述符与普通空 stdin；自有进程树/EOF/退出保护，外部服务不被认领 |
| 构建资源 | 0425c94：LF/CRLF 指纹假漂移和 Tauri 目标中旧 dev0/rc1 dist-info 残留；c85673c：ICO 更新未触发 Cargo Windows 资源重建 |
| Provider / SDK | 21e7e51、cde6732、1ed3d82、78a152b：API Key 创建入口、凭据与 Provider 两步部分成功的引用/幂等保护、新协议/SDK 字段校验、云目标/身份/本机 URI；未知标识符原型属性查找、平台限制；失败/取消/连接变化后不得继续创建 |
| Skill / Context | 9d0c788：readonly Skill PATCH 误带 definition 导致 403、错误删除入口；最新 ETag 下只修改 enabled；未知/缺失与空集合区分；全局双列 dl 挤压长路径 |
| 停靠 / 菜单 | 8bc2e27、d3d73e9 及后续显式 fix：卸载时保存浮动窗口零尺寸、快速拖动手势竞争、隐藏阶段聚焦失败、关闭后残留、Enter/Space 关闭、外部点击/父级裁切/键盘入口 |
| 工作流 | 1a4dda9、d2a0b3a、f670ac5：测量尺寸丢失、受控连线丢选中、节点/连线删除回调覆盖；节点改名同步入口/边/branch/loop/Binding JSON Pointer/布局，保留常量和外部引用 |
| 创建与标题 | 95c90b5、3ee5a73、cddea15：首发原子请求不重复 createTurn、专用请求等待上限；标题独立观察、历史 404 停止、最新 Session 保护改名；明确拒绝解锁，未知结果保留原键原文 |
| 准备 / 生命周期 | 28c1b34、a76561c、233ec5c：无 run_id 的准备失败缺少观察；归档用最新版本；204/202 区别；删除后清缓存、防旧请求回填、404/410 清旧内容、过期分页有界恢复、退役创建回执不能换键复活 |
| 输入 / 失败 / 流式 | 7ecad8c、a697530、a8fd172：输入高度和末尾光标；失败卡和正确代次诊断；思考标记及 50ms 增量合并、终态即时发布、历史 Markdown/高亮复用、按需工具详情和局部错误恢复 |

样式反馈和多次交互取舍应按后续记录理解。例如 S25 的隐藏菜单关闭按钮后来在 S26 恢复，不能依据早期阶段再次移除。最近源码包含的行为与未复现原生问题，见[维护基线](2026-09-19-maintenance-baseline.md)的证据边界。
