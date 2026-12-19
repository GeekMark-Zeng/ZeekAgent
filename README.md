# ZeekAgent

[简体中文](README.zh-CN.md) · [First task](Docs/guides/studio-client.md) · [Handbook](Docs/README.md) · [Architecture](Docs/architecture/system.md) · [API](Docs/reference/api/api-reference.md)

**A desktop coding assistant for work that spans repositories.**

Ask a question in one project or give HyperAgent a release check that spans several. Each workspace keeps its own conversation, permissions and changes. Follow the short updates in chat, then open the exact workspace to inspect the diff or test result.

**Run `npm start` at the repository root.** On a fresh checkout, run `npm run setup` first.

![Studio showing a cache strategy comparison and the workspace file tree](Docs/assets/workbench.png)

*Studio with example project data. The table compares two cache strategies in the demo.*

## Start on Windows x64

Use Node.js 22.12 or newer, npm and uv 0.13.15 or newer. Run these commands at the repository root. The first build downloads the pinned Python runtime, SDKs and browser dependencies.

~~~powershell
npm run setup
npm run desktop:dev
~~~

Already installed the client dependencies? Skip setup. For subsequent launches use **`npm start`**. Studio manages CoreService for you.

1. In **Settings → Providers & Models**, save a connection, test a model and select it for your session.
2. Open a project folder. Choose read-only access for a first review.
3. Ask *“Find the code that writes the cache. Show me one change that could leave a stale value, with file and line references.”*

Workspace data lives on this machine. A remote model can receive your prompt and project context. Check the provider and scope before working with private code.

## From a question to a change

| When you want to… | Use |
| --- | --- |
| Fix a bug in one repository | A [workspace session](Docs/guides/studio-client.md) with tools, terminal results and a browser |
| Check that the API and the UI agree | [HyperAgent](Docs/guides/hyperagent.md) to delegate, track blockers and return to each source |
| Compare revisions | [Changes and checkpoints](Docs/guides/review.md) to inspect one step or a whole task |
| Ask for stronger evidence | [Goal verification](Docs/architecture/verification.md) and its independent checks |
| Reuse a procedure | [Workflows, agents and skills](Docs/guides/automation.md) |

![Reviewing changes to keyboard shortcuts and saved data side by side](Docs/assets/diff.png)

## Develop from the root

| Command | Purpose |
| --- | --- |
| `npm run desktop:dev` | Open the desktop app with renderer hot reload |
| `npm run build` | Type-check and build Studio |
| `npm run desktop:run` | Open the existing build |
| `npm run core:setup` · `npm run core:dev` | Set up and run a separate local service |
| `npm run check:docs` | Validate both languages, links and catalogs |

See [build and packaging](Docs/guides/studio-development.md), [offline tests](Docs/verification/README.md) and the [repository map](Docs/overview/project-structure.md).
