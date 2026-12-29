---
status: current
reviewed: 2026-12-30
---

# Reuse a procedure

[简体中文](automation.zh-CN.md) · [Handbook](../README.md)

For a repeatable review procedure across projects, start with a skill. Use a workflow when order and approval points must be explicit.

| Resource | Use it for | Check before enabling |
| --- | --- | --- |
| Agent | A role with instructions and tools | Inherited settings, model, delegation and effective permissions |
| Skill | A reusable procedure | Source, scope and required tools |
| MCP server | External tools | Transport, command or destination, secrets and trust boundary |
| Workflow | An explicit sequence with branches | Typed inputs, transitions, approvals and version |

![Workflow branching to manual review or release notes, with approval settings open](../assets/workflow.png)

## Build a small review workflow

1. Create a draft in Workflows. Give the initial Agent node one input, such as a change description.
2. Ask for a list of risks with file references. Connect its output to the end node. Use a human approval step before an operation that requires a decision.
3. Inspect the YAML, validate the graph and save it. Test with a disposable workspace and inspect the trace. Record the version used for the run.

For a local MCP server, check the executable, arguments, working directory and environment. For a network transport, confirm the endpoint and authentication. A trusted host process has different access from a workspace tool. Review the effective access before connecting. Arbitrary workflow code nodes and interactive terminals are outside the current scope.

## Example — review import compatibility

| Step | Input | Completion condition |
| --- | --- | --- |
| Read changes | Permitted file list | Identify affected interfaces and original fields |
| Branch | Whether a field changed meaning | Return a summary if unchanged and request a decision otherwise |
| Approval | Change description and risks | Record the choice. On refusal, skip subsequent writes |
| Review | Run version, trace and tool results | Identify which step read a file and where it is waiting |

Before saving, check both paths on a small example, including a denied approval and missing inputs. After an update, check the version selected for new work. A resumed run must still match its recorded steps.

## Can Sim call a workflow?

Sim can call an authorized inline workflow selected at admission if neither the graph nor any nested graph contains an agent node. Run the complete agent-based example above separately. For a reusable review method, consider a skill first. Its instructions cannot lift workspace restrictions.

[Workflow selection](../../adapters/storage/native/src/workflows/inline.rs) · [Container MCP](mcp-container.md) · [Tool permissions](../architecture/tools.md) · [Approval recovery test](../../tests/compatibility/runtime/inline-approval.test.mjs)
