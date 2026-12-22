"""Workspace registration is a durable, user-authorized local operation."""

import os
from pathlib import Path

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import native_client, post, resource
from tests.compatibility.test_native_coordination import ROOT, configure, wait_for

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native service."
)


def submit(client, epoch, text, goal=None, key=None):
    path = ROOT + "/objectives" + (f"/{goal}/inputs" if goal else "")
    return post(client, path, {"database_epoch": epoch, "text": text}, key=key, status=202)


def entry(client, receipt):
    goal = receipt["objective_id"]
    rev = receipt["input_revision"]
    (item,) = resource(client, ROOT + f"/objectives/{goal}/inputs?input_revision={rev}")["items"]
    assert_design_schema("HyperInputSummary", item)
    assert item["delivery_state"] == "workspace_registration"
    assert not item["planning"]
    (registration,) = item["workspace_registrations"]
    return registration


def job(client, job_id):
    result = wait_for(client, "/jobs/" + job_id, lambda j: j["status"] not in {"running", "queued"})
    assert_design_schema("Job", result)
    assert result["status"] == "succeeded", result
    return result["result"]


def register(client, epoch, receipt, target, *, create=False, base=None, status=202, key=None):
    body = {
        "database_epoch": epoch,
        "source_input_id": receipt["input_id"],
        "root_path": str(target),
        "create_directory": create,
    }
    if base is not None:
        body["base_path"] = str(base)
    return post(client, ROOT + "/workspace-registrations", body, key=key, status=status)


def test_one_off_command_registers_the_exact_directory_and_keeps_its_receipt_after_restart(
    tmp_path,
):
    folder = tmp_path / "yard with spaces!"
    text = f"\u8bf7\u5728\u201c{folder}\u201d\u65b0\u5efa\u7a7a\u5de5\u4f5c\u533a\u3002"
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        created = submit(client, epoch, text, key="first-message")
        pending = entry(client, created)
        assert job(client, pending["job_id"])["outcome"] == "created"
        assert folder.is_dir() and not list(folder.iterdir())
        assert resource(client, "/sessions")["items"] == []
    with native_client(tmp_path / "profile") as client:
        assert submit(client, epoch, text, key="first-message") == created
        done = entry(client, created)
        assert done["status"] == "succeeded" and done["outcome"] == "created"
        assert Path(done["root_path"]) == folder
        receipt = submit(
            client, epoch, f'Register the workspace at "{folder}".', created["objective_id"]
        )
        second = register(client, epoch, receipt, folder, key="second")
        assert job(client, second["job_id"])["outcome"] == "reused"
        assert entry(client, created) == done
        assert entry(client, receipt)["workspace_id"] == done["workspace_id"]
        assert resource(client, ROOT + "/objectives")["items"][0]["directory_status"] == "reused"


def test_existing_workspace_placement_is_idempotent_and_does_not_start_development(tmp_path):
    folder = tmp_path / "records"
    folder.mkdir()
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        source = submit(client, epoch, f'Inspect the inventory in the workspace "{folder}".')
        accepted = register(client, epoch, source, folder, key="ensure")
        assert register(client, epoch, source, folder, key="ensure") == accepted
        assert job(client, accepted["job_id"])["outcome"] == "registered"
        assert len(resource(client, "/workspaces")["items"]) == 1
        assert resource(client, "/sessions")["items"] == []


def test_a_relative_leaf_cannot_be_redirected_to_a_neighbor(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        source = submit(
            client, epoch, f'Create an empty workspace named "Harbor" relative to "{parent}".'
        )
        register(client, epoch, source, "Harbor", base=tmp_path, create=True, status=403)
        accepted = register(client, epoch, source, "Harbor", base=parent, create=True)
        assert job(client, accepted["job_id"])["outcome"] == "created"
        assert (parent / "Harbor").is_dir() and not (tmp_path / "Harbor").exists()


@pytest.mark.parametrize(
    "request_text,reason",
    [
        ("Do not create an empty workspace at {root}.", "directory_creation_not_authorized"),
        ("Use the workspace at {root}.", "directory_creation_not_authorized"),
        ("Example: Create an empty workspace at {root}.", "directory_creation_not_authorized"),
        ("Create the workspace at {root}-other.", "path_not_in_user_input"),
    ],
)
def test_a_path_reference_cannot_grant_creation(tmp_path, request_text, reason):
    folder = tmp_path / "ledger"
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        source = submit(client, epoch, request_text.format(root=folder))
        blocked = register(client, epoch, source, folder, create=True, status=403)
        assert blocked["error"]["details"]["reason"] == reason
        assert not folder.exists()


def test_unavailable_directory_keeps_the_existing_objective_unchanged(tmp_path):
    missing = tmp_path / "missing"
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        first = submit(client, epoch, "Assess the release risk.")
        source = submit(
            client, epoch, f'Register the workspace at "{missing}".', first["objective_id"]
        )
        note = entry(client, source)
        assert note["status"] == "failed" and note["reason"] == "directory_missing"
        path = ROOT + "/objectives/" + first["objective_id"]
        assert resource(client, path)["input_revision"] == first["input_revision"]
        assert not resource(client, path).get("directory_status")
        assert not missing.exists()


def test_registering_a_file_reports_the_original_reason_without_touching_it(tmp_path):
    target = tmp_path / "existing-file"
    target.write_text("owner data", encoding="utf-8")
    with native_client(tmp_path / "profile") as client:
        epoch = configure(client, enabled=True)
        source = submit(client, epoch, f'Register the workspace at "{target}".')
        result = register(client, epoch, source, target, status=422)
        assert result["error"]["details"]["reason"] == "not_directory"
        assert not resource(client, "/workspaces")["items"]
    assert target.read_text(encoding="utf-8") == "owner data"


def test_profile_itself_is_never_registered_as_a_project(tmp_path):
    profile = tmp_path / "profile"
    with native_client(profile) as client:
        epoch = configure(client, enabled=True)
        source = submit(client, epoch, f'Register the workspace at "{profile}".')
        register(client, epoch, source, profile, status=403)
        assert not resource(client, "/workspaces")["items"]


@pytest.mark.parametrize("create", [False, True], ids=["existing", "new"])
def test_a_project_registers_only_its_original_path_before_dispatch(tmp_path, create):
    import json

    from tests.compatibility.native_service import local_model
    from tests.compatibility.test_native_coordination import install, plan, wait_plan
    from tests.compatibility.test_native_runtime import response, route

    folder = tmp_path / "Inventory"
    if not create:
        folder.mkdir()
    text = (
        f'Create an empty workspace at "{folder}", then review the ledger.'
        if create
        else f'Check the ledger in "{folder}".'
    )
    with (
        local_model(route(lambda _: response(json.dumps(plan(text, folder))))) as (url, _),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = install(client, url)
        source = submit(client, epoch, text)
        path = ROOT + "/objectives/" + source["objective_id"]
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        (item,) = resource(client, path + "/inputs")["items"]
        (management,) = item["workspace_registrations"]
        done = job(client, management["job_id"])
        assert done["outcome"] == ("created" if create else "registered")
        (target,) = resource(client, path + "/target-resolutions")["items"]
        assert target["basis"] == "path" and target["workspace"]["id"] == done["workspace_id"]
        assert target["work_item_id"]
        assert resource(client, path)["work_item_count"] == 1
        assert not resource(client, path).get("directory_status")
        assert not resource(client, "/sessions")["items"]


def test_a_replacement_placed_before_the_planner_returns_has_no_authority(tmp_path):
    import json

    from tests.compatibility.native_service import local_model
    from tests.compatibility.test_native_coordination import install, plan, wait_plan
    from tests.compatibility.test_native_runtime import response, route

    folder = tmp_path / "Reports"
    folder.mkdir()
    text = f'Check the ledger in "{folder}".'

    def respond(_):
        folder.rename(tmp_path / "Original")
        folder.mkdir()
        return response(json.dumps(plan(text, folder)))

    with local_model(route(respond)) as (url, _), native_client(tmp_path / "profile") as client:
        source = submit(client, install(client, url), text)
        path = ROOT + "/objectives/" + source["objective_id"]
        assert wait_plan(client, path)["planning"]["status"] == "proposed"
        (item,) = resource(client, path + "/inputs")["items"]
        (management,) = item["workspace_registrations"]
        final = wait_for(
            client,
            "/jobs/" + management["job_id"],
            lambda j: j["status"] not in {"running", "queued"},
        )
        assert final["status"] == "failed"
        assert not resource(client, "/workspaces")["items"]
        assert not resource(client, ROOT + "/tasks")["items"]
