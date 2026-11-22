"""A managed workspace uses the user's verification choice at its native task boundary."""

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_task
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_workspace_profiles import profile


async def test_new_workspace_developments_inherit_goal_across_plans(tmp_path):
    aliases = ["Harbor", "Archive"]
    titles = [f"Inspect the release note in {name}." for name in aliases]
    proposals = [{"outcome": titles[0], "workspace_reference": aliases[0]}]
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        for name in aliases:
            await profile(client, tmp_path / name / "project", aliases=[name])
        epoch = await allow_dispatch(client)
        body = {
            "database_epoch": epoch,
            "text": titles[0],
            "execution_settings": {
                "verification_strategy": "goal",
                "permission_level": "workspace_full",
            },
        }
        created = await client.post(ROOT + "/objectives", json=body, headers=key("first"))
        assert created.status_code == 202, created.text
        goal = created.json()["objective_id"]
        endpoint = f"{ROOT}/objectives/{goal}"
        first = await wait_task(app, client, goal, "dispatched")
        proposals[:] = [{"outcome": titles[1], "workspace_reference": aliases[1]}]
        followup = {"database_epoch": epoch, "text": titles[1]}
        updated = await client.post(endpoint + "/inputs", json=followup, headers=key("second"))
        assert updated.status_code == 202, updated.text
        await wait_plan(client, goal, "proposed")
        second = await wait_task(app, client, goal, "dispatched")
        assert [row["outcome"] for row in [first, second]] == titles
        assert [row["input_revision"] for row in [first, second]] == [1, 2]
        for row, permission in [(first, "workspace_full"), (second, "workspace_readonly")]:
            detail = (await client.get(f"{ROOT}/tasks/{row['id']}")).json()
            assert detail["execution"]["verification_strategy"] == "goal"
            native = (
                await client.get(f"/api/v1/sessions/{detail['session_id']}/developments")
            ).json()
            (development,) = native["items"]
            assert development["id"] == detail["development_id"]
            assert development["verification_policy"]["strategy"] == "goal"
            assert detail["run_permission"] == permission
        repeated = await client.post(endpoint + "/inputs", json=followup, headers=key("second"))
        assert repeated.status_code == 202 and repeated.json() == updated.json()
