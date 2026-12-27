# ZeekAgent

[简体中文](README.zh-CN.md) · [First task](docs/guides/studio-client.md) · [Handbook](docs/README.md) · [Architecture](docs/architecture/system.md) · [API](docs/reference/api/api-reference.md)

**A desktop coding assistant for work that spans repositories.**

Ask a question in one project or give HyperAgent a release check that spans several. Each workspace keeps its own conversation, permissions and changes. Follow the short updates in chat, then open the exact workspace to inspect the diff or test result.

**Start at the repository root.** Use `npm run setup` on a fresh checkout, then `npm start`. If you have a pre-migration profile, follow the isolation step below first.

![Studio showing a cache strategy comparison and the workspace file tree](docs/assets/workbench.png)

*Studio with example project data. The table compares two cache strategies in the demo.*

## Start on Windows x64

Build from the repository root with Node.js 22.12+, npm, Rust for the MSVC x64 host, C++ Build Tools and a Windows SDK. Setup installs the locked client dependencies. The first service build also fetches the locked Rust crates.

**Already using Studio?** Studio ships the Rust service and keeps migration offline. In a separate PowerShell window, set the following variable **before** starting Studio to try it in an empty profile. Close that shell to discard the override. Keep your usual profile and its matching runtime together until [offline migration and recovery checks](docs/guides/studio-development.md) are complete.

~~~powershell
$env:STUDIO_PROFILE_DIR = Join-Path $PWD ('.dev\studio-client\tmp\check-' + [guid]::NewGuid())
~~~

Studio manages the built-in service. Skip setup once client dependencies are installed.

~~~powershell
npm run setup
npm run desktop:dev
~~~

1. In **Settings → Providers & Models**, save a connection, test a model and select it for your session.
2. Open a project folder. Choose read-only access for a first review.
3. Ask *“Find the code that writes the cache. Show me one change that could leave a stale value, with file and line references.”*

Workspace data lives on this machine. A remote model can receive your prompt and project context. Check the provider and scope before working with private code.

## From a question to a change

| When you want to… | Use |
| --- | --- |
| Fix a bug in one repository | A [workspace session](docs/guides/studio-client.md) with tools, terminal results and a browser |
| Check that the API and the UI agree | [HyperAgent](docs/guides/hyperagent.md) to delegate, track blockers and return to each source |
| Compare revisions | [Changes and checkpoints](docs/guides/review.md) to inspect one step or a whole task |
| Let one agent build and check the result | [Sim mode](docs/architecture/execution.md) for autonomous testing, repair and delivery |
| Ask for stronger evidence | [Goal verification](docs/architecture/verification.md) and its independent checks |
| Reuse a procedure | [Workflows, agents and skills](docs/guides/automation.md) |

![Reviewing changes to keyboard shortcuts and saved data side by side](docs/assets/diff.png)

## How it works

The Electron host owns the connection to a Rust service. Each task has a durable execution record. Tools check permissions and isolated inputs before acting. A checkpoint can resume eligible work or preview a separate replay. HyperAgent links a coordination request to the workspace sessions that carry it out.

[Explore the architecture](docs/architecture/core-service-rust.md) · [Compare the task modes](docs/verification/results.md) · [Inspect recovery behavior](docs/guides/review.md)

## Develop from the root

| Command | Purpose |
| --- | --- |
| `npm run desktop:dev` | Open the desktop app with renderer hot reload |
| `npm run build` | Type-check and build Studio |
| `npm run desktop:run` | Open the existing build |
| `npm run core:setup` · `npm run core:dev` | Set up and run a separate local service |
| `npm run check:docs` | Validate both languages, links and catalogs |

See [build and packaging](docs/guides/studio-development.md), [offline tests](docs/verification/README.md) and the [repository map](docs/overview/project-structure.md).
