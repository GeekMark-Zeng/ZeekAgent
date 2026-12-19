"""Packaged skills are discoverable, read-only, overridable and loaded progressively."""

import os

from tests.api.test_skills import skills as skills
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport
from tests.runtime.test_skills import system_text
from zeekagent.adapters.engines.runtime.execution.internal.configuration.skill_discovery import (
    SkillRoot,
    discover_skills,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService

NAMES = {
    "zeek-debugging",
    "zeek-code-review",
    "zeek-api-changes",
    "zeek-data-migrations",
    "zeek-verification",
}


async def test_builtin_skills_are_read_only_but_can_be_disabled_and_overridden(skills):
    _, client, _ = skills
    items = (await client.get("/api/v1/skills")).json()["items"]
    assert {x["definition"]["name"] for x in items} == NAMES
    assert all(x["source"]["scope"] == "builtin" and not x["source"]["writable"] for x in items)
    item = next(x for x in items if x["definition"]["name"] == "zeek-debugging")
    url = f"/api/v1/skills/{item['id']}"
    denied = await client.patch(
        url, json={"definition": item["definition"]}, headers={"If-Match": f'"{item["version"]}"'}
    )
    assert denied.status_code == 403
    disabled = await client.patch(
        url, json={"enabled": False}, headers={"If-Match": f'"{item["version"]}"'}
    )
    assert disabled.status_code == 200 and disabled.json()["enabled"] is False
    override = await client.post(
        "/api/v1/skills",
        headers={"Idempotency-Key": "override"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "zeek-debugging",
                "description": "Local debugging rules.",
                "body": "Use the local test command.",
            },
        },
    )
    assert override.status_code == 201
    items = (await client.get("/api/v1/skills")).json()["items"]
    current = next(x for x in items if x["definition"]["name"] == "zeek-debugging")
    assert current["source"]["scope"] == "user_zeek"
    assert [x["scope"] for x in current["overridden_sources"]] == ["builtin"]


def test_installer_hardlinks_are_readable_only_for_trusted_builtin_sources(tmp_path):
    source = tmp_path / "package" / "example"
    source.mkdir(parents=True)
    body = "---\nname: example\ndescription: Example skill.\n---\nInspect the code.\n"
    (source / "SKILL.md").write_text(body)
    linked = tmp_path / "linked" / "example"
    linked.mkdir(parents=True)
    os.link(source / "SKILL.md", linked / "SKILL.md")
    builtin = discover_skills([SkillRoot(linked.parent, "builtin")])
    ordinary = discover_skills([SkillRoot(linked.parent, "user_common")])
    assert len(builtin.skills) == 1 and not builtin.diagnostics
    assert not ordinary.skills and ordinary.diagnostics


def test_builtin_identity_survives_installation_directory_changes(tmp_path):
    identifiers = []
    for name in ("first-install", "second-install"):
        root = tmp_path / name
        directory = root / "example"
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            "---\nname: example\ndescription: Example skill.\n---\nInspect the code.\n"
        )
        identifiers.append(discover_skills([SkillRoot(root, "builtin")]).skills[0].id)
    assert identifiers[0] == identifiers[1]


async def test_builtin_skill_body_is_loaded_only_after_the_agent_requests_it(execution):
    runs, driver, session, _, _, _ = execution
    requests = install_transport(execution, [("use_skill", {"name": "zeek-debugging"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    assert "zeek-debugging" in system_text(requests[0])
    assert "Form a specific hypothesis" not in system_text(requests[0])
    assert "Form a specific hypothesis" in system_text(requests[1])
    context = await ContextService(runs.database).get(session_id=session)
    assert context.skill_names == ["zeek-debugging"]
    assert len(context.skill_sources) == 1
