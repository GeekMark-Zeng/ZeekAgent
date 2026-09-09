"""Recompute workflow dependency identities from complete frozen public resource snapshots."""

from zeekagent.domain.serialization import content_digest
from zeekagent.domain.workflow_resources import WorkflowDependencies


def dependency_digests(dependencies: WorkflowDependencies) -> dict[str, str]:
    result = {}
    for name, agent in dependencies.agents.items():
        result[name] = content_digest(
            {
                "agent": agent.model_dump(mode="json"),
                "model": dependencies.models[name].model_dump(mode="json")
                if name in dependencies.models
                else None,
                "mcp": [
                    item.model_dump(mode="json") for item in dependencies.agent_mcp.get(name, [])
                ],
                **(
                    {"skills": [item.model_dump(mode="json") for item in dependencies.skills[name]]}
                    if name in dependencies.skills
                    else {}
                ),
                **(
                    {
                        "delegates": [
                            item.model_dump(mode="json") for item in dependencies.delegates[name]
                        ]
                    }
                    if name in dependencies.delegates
                    else {}
                ),
                **(
                    {
                        "fallbacks": [
                            item.model_dump(mode="json") for item in dependencies.fallbacks[name]
                        ]
                    }
                    if name in dependencies.fallbacks
                    else {}
                ),
            }
        )
    result.update(
        {
            name: content_digest(tool.model_dump(mode="json"))
            for name, tool in dependencies.mcp.items()
        }
    )
    result.update(
        {name: version.compiled_graph_digest for name, version in dependencies.subgraphs.items()}
    )
    return result
