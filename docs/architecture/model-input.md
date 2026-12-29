---
status: current
reviewed: 2026-12-29
---

# Prompts and tools in one model request

[简体中文](model-input.zh-CN.md) · [Handbook](../README.md) · [Compare modes](execution.md)

The last visible chat message is only one part of a request. To explain why the browser appeared on one turn and disappeared on the next, check the actor and permissions, the offered definitions and the provider capability. Discoverable, offered and authorized to execute are three different states.

## Inside a main agent request

This is the logical assembly order in the service. Tools are structured request fields. Provider adapters translate to the wire format.

| Layer | Typical contents | Source |
| --- | --- | --- |
| Base role | Language, working style, evidence and authority | [Standard prompt](../../resources/prompts/standard-system.txt) or [Sim prompt](../../harnesses/minimal/native/src/lib.rs) |
| Task constraints | Custom agent prompt, selected skills, applicable directory instructions and workspace access | [Request assembly](../../apps/server/src/runtime/exchange.rs) |
| Conditional material | Preliminary review plan, assignment duties, handoff files, recalled notes, repair guidance or original passage labels | The host selects by authority and stage |
| Tool definitions | Canonical names or aliases, descriptions, current schemas, programs and timeouts | [Access filtering](../../core/runtime/src/input.rs) and [catalog](../../core/tools/src/lib.rs) |
| Working view | Retained user messages, assistant replies, tool batches and eligible summaries | [Context selection](context.md) |
| Temporary information | Eligible coverage reminder, file references, execution feedback and reclamation hints | The [runtime](../../core/runtime/src/shortcuts/mod.rs) edits only the outgoing copy |

The original request remains authoritative. Standard asks the agent to plan by dependency, implement, verify and delegate only with authorization. Sim gives the same agent control over investigation, tests, repairs and context. The built-in default role does not add a second copy of the Standard prompt. Tool output, historical summaries and recalled notes confer no authority.

Rules and references travel separately. Retrieved notes, assignment labels, handoff lists and review findings enter runtime data marked `instructions: false` and `grants: false`. The host omits an assignment label already present in the request. When a long passage is in the current input and its opening uniquely locates it, the label table retains the opening and exact criterion ID. Ambiguous matches keep the full text. Acceptance continues to use the original passage and bound evidence.

[Child developers](../../apps/server/src/tasks/children.rs) receive a restricted instruction and an assignment. [Reviewers](../../apps/server/src/review/prompt.rs) follow a separate reporting contract. [Coordination requests](../../adapters/storage/native/src/hyper/jobs.rs) focus on intent, workspaces and objectives. Reading the main prompt alone cannot reveal these other inputs.

## How tools reach the model

~~~mermaid
flowchart TD
  A[Host capabilities] --> C[Filter tools]
  B[Role and grants] --> C
  C --> D[Select tools]
  D --> E[This request]
  E -->|Discover and load| D
  E -->|Propose action| F[Run if allowed]
  F --> G[Record outcome]
~~~

| Category | Initial Standard candidates | Initial Sim candidates |
| --- | --- | --- |
| Read and search | `list_directory`, `read_file`, `search_files`, `search_content`, `read_artifact` | `read` combines file and directory access. Load artifacts on demand |
| Modify | `write_file`, `edit_file` | `write`, `edit` |
| Validate | `run_validation` | `run` defaults to validation |
| User and context | `ask_user`, `manage_context`, `search_tools` | `search_tools` |
| Delegate development | If authorized, initially `start_agent_task`. Unsettled work brings in the management tools allowed for its parent | Unavailable even through discovery |
| Managed work | Can add `report_to_coordinator`, `run_browser`, `submit_verification` and handoff tools if authorized | A self-directed worker can discover reporting. Formal submission is unavailable |

The table assumes ordinary dynamic configuration. Git, removal, workspace commands, network, extensions, skills and eligible workflows are typically loaded on demand. With dynamic tools disabled or discovery unavailable, the service can expose the authorized catalog at once and remove `search_tools`. A restricted test supplement has its own smaller set. A model without tool calling receives no tool definitions.

## Example — discover a browser before using it

Suppose a Sim agent has changed a web page and wants to check a narrow viewport. First it can call `search_tools` with these arguments.

~~~json
{"query":"run_browser","include_schema":true,"load":true}
~~~

1. Search only the current authorized catalog. `query` matches canonical names, exposed names and descriptions. Up to three results appear by default. `limit` ranges from 1 to 5.
2. Schema retrieval requires an exact name. Loading requires an exact or unique match. The returned `name` identifies the underlying capability and `call_as` names the tool to use.
3. `loaded_next_turn` takes effect on the next exchange after the whole batch settles. An existing `run` alias cannot execute a newly requested workspace operation in the same batch. Schema-only discovery returns the definition. If the model also requests loading, the next tool catalog supplies the parameters and the history omits a redundant copy.

In Sim, loading `run_shell` can add `target: workspace` to the same `run` tool. For a test on frozen inputs, these arguments suffice if `node` is registered and the test depends only on these two files.

~~~json
{"program":"node","argv":["--test","test.mjs"],"input_paths":["import.mjs","test.mjs"]}
~~~

A dynamically selected tool expires after three settled batches without use and can be rediscovered. Loaded `get_process` and `stop_process` remain selected subject to live authorization. Fixed tools and tools attached to active work have their own selection rules. A loaded tool can disappear after permissions tighten between requests. See [command inputs, file boundaries and browsers](tools.md).

## Why similar contexts can yield different cache hits

Tools, rule versions, selected messages, images and trailing notes can all change between requests. Cache behavior depends on what the provider can reuse. Hold model, mode, sample and endpoint constant, then compare input and cache reads separately for implementation, repair and review. Changes in the mix of phases affect the overall rate.

The [current adapter](../../adapters/models/native/src/payload/channels.rs) has a specific optimization for the official OpenAI Responses endpoint. When a name matches its GPT-5.6 through 5.9 or GPT-6 family rules, retention is unspecified and a runtime context note ends the request, it attempts to place an explicit breakpoint on the final text of each complete tool-result batch. This changes only the outgoing copy. Other protocols and compatible endpoints do not use this rule. History, permissions, checkpoints and retention settings stay unchanged. Consult the actual receipt for hits.

[Memory selection](memory.md) · [Tool schemas](../../core/tools/src/definitions.rs) · [Actor allowlist](../../adapters/storage/native/src/configuration/resources/selection.rs) · [Register a tool](../implementation/core-service/tool-contracts.md) · [Model settings](../guides/providers-and-models.md)
