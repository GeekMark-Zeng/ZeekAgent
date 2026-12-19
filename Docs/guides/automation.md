---
status: current
reviewed: 2026-12-19
---

# Reuse a procedure

[简体中文](automation.zh-CN.md) · [Handbook](../README.md)

![Workflow editor with an agent, an output and a properties panel](../assets/workflow.png)

| Resource | Use it for | Check before enabling |
| --- | --- | --- |
| Agent | A role with instructions and tools | Inherited settings, model, delegation and effective permissions |
| Skill | A reusable procedure | Source, scope and required tools |
| MCP server | External tools | Transport, command or destination, secrets and trust boundary |
| Workflow | An explicit sequence with branches | Typed inputs, transitions, approvals and version |

### Build a small review workflow

1. Create a draft in Workflows. Give the initial Agent node one input, such as a change description.
2. Ask for a list of risks with file references. Connect its output to the end node. Use a human approval step before an operation that requires a decision.
3. Inspect the YAML, validate the graph and save it. Test with a disposable workspace and inspect the trace. Record the version used for the run.

For a local MCP server, check the executable, arguments, working directory and environment. For a network transport, confirm the endpoint and authentication. A trusted host process has different access from a workspace tool. Review the effective access before connecting. Arbitrary workflow code nodes and interactive terminals are outside the current scope.
