# ZeekAgent

[简体中文](README.zh-CN.md) · [First task](docs/guides/studio-client.md) · [Handbook](docs/README.md) · [Architecture](docs/architecture/system.md) · [API](docs/reference/api/api-reference.md)

**ZeekAgent is a desktop coding assistant for local projects.** Ask it to trace code, fix a defect or run tests. Inspect the resulting changes and execution records alongside the answer.

Work directly with a workspace agent in one repository. For a release spanning a frontend, an API and documentation, ask HyperAgent to assign work by project. Follow progress and blockers in the main conversation, then open a linked workspace to see its instructions, tests and changes.

[Start Studio](#start-on-windows-x64) · [Compare modes](docs/architecture/execution.md) · [Context management](docs/architecture/context.md) · [Recorded results](docs/verification/README.md#read-the-results)

![Studio showing a cache strategy comparison and the workspace file tree](docs/assets/workbench.png)

*Studio with example project data. The table compares two cache strategies in the demo.*

## Start on Windows x64

Use PowerShell at the repository root. Prepare Node.js 22.12+, npm, Rust for MSVC x64, C++ Build Tools and a Windows SDK. Initial setup and build download locked dependencies.

**Have a profile awaiting migration?** Set this variable in a separate terminal first to try Studio with an empty profile. Closing the shell drops the override and leaves the test directory in place. Keep the original profile and matching runtime through [offline review](docs/guides/profile-migration.md) and [cutover checks](docs/guides/profile-cutover.md). New users can skip this step.

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
~~~

Install dependencies on a fresh checkout and start the desktop app. For subsequent launches run `npm start`, an alias for `npm run desktop:dev`. Studio starts the bundled Rust service.

~~~powershell
npm run setup
npm run desktop:dev
~~~

1. Save a connection under [Providers & Models](docs/guides/providers-and-models.md) and select a tool-capable session model.
2. Open a familiar project, create a session and select **Workspace read-only**. Remote models may receive your question, file excerpts and tool results. Check the provider and the scope first.
3. Try the following question with a feature from your project. Expand the execution trace to check which files the agent actually read.

> Find the import entry point and explain what happens on a duplicate submission. Cite files and line numbers. Keep the project unchanged.

## From a question to a change

To fix duplicate imports next, confirm the allowed files, choose an appropriate workspace permission and select how the task should run.

| Path | Good fit | How it finishes |
| --- | --- | --- |
| [Standard](docs/architecture/standard.md) | Routine development with scoped delegation when useful | Review follows changes, risks and explicit requirements |
| [Standard + Goal](docs/architecture/verification.md) | Confirm duplicate rejection, preservation and retry after restart | An independent reviewer checks each requirement against actual evidence |
| [Sim](docs/architecture/minimal.md) | One agent investigating, implementing and testing | The agent decides when to repair and deliver. Execution receipts remain available |

Open [changes](docs/guides/review.md) from the corresponding answer and inspect the whole task or one checkpoint. See the [same-model comparison](docs/verification/stock-astra.md) for an example of scoring delivered behavior separately from formal review.

![Reviewing changes to keyboard shortcuts and saved data side by side](docs/assets/diff.png)

## How it works

- **What reaches the model?** [Prompts and tools](docs/architecture/model-input.md), [selected message groups](docs/architecture/context.md) and [long-term memory](docs/architecture/memory.md) shape the next request. Studio retains the conversation for review.
- **Who executes an action?** The Electron host connects to the [Rust service](docs/architecture/core-service-rust.md). The model proposes an action. The service checks [permissions and input revisions](docs/architecture/tools.md) and records the outcome. After interruption, check the [recovery point](docs/guides/recovery.md).
- **How do projects work together?** [HyperAgent](docs/guides/hyperagent.md) links an objective to workspace orders. Each workspace retains its permissions, sessions and changes. [Workflows and skills](docs/guides/automation.md) let you reuse procedures.

## Develop from the root

| Command | Purpose |
| --- | --- |
| `npm run desktop:dev` | Open the desktop app with renderer hot reload |
| `npm run build` | Type-check and build Studio |
| `npm run desktop:run` | Open the existing build |
| `npm run core:setup` · `npm run core:dev` | Set up and run a separate local service |
| `npm run check:docs` | Validate both languages, links and catalogs |

See [build and packaging](docs/guides/studio-development.md), [offline tests](docs/verification/README.md) and the [repository map](docs/overview/project-structure.md).
