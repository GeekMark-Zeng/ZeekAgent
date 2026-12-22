"""Synthetic Studio paths. No user's Studio profile is inspected."""

import os
import subprocess

import pytest

from tests.compatibility.native_service import API, native_client, post, resource
from tests.compatibility.test_native_coordination import configure
from tests.compatibility.test_native_workspace_registration import entry, register, submit

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Requires a native Windows service build.",
)


def directory(root, name):
    path = root / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def work(client, path, status=201):
    return post(client, "/workspaces", {"root_path": str(path)}, status=status)


def test_studio_protects_only_its_own_profile_and_preview_trees(tmp_path):
    home = directory(tmp_path, "dev.zeekagent.studio")
    with native_client(home / "core-dev") as client:
        for name in (
            "core",
            "core.native",
            "electron",
            "electron-dev",
            "tmp",
            "tmp/browser-previews",
        ):
            work(client, directory(home, name), 403)
        for mode in ("electron", "electron-dev"):
            leaf = directory(home, f"tmp/browser-previews/{mode}/worker")
            work(client, leaf, 403)
        for name in ("tmp/notes", "tmp/browser-previews-other", "core-tools", "electron-app"):
            work(client, directory(home, name))
        assert len(resource(client, "/workspaces")["items"]) == 4


def test_standalone_data_directory_named_core_does_not_reserve_its_siblings(tmp_path):
    with native_client(tmp_path / "core") as client:
        work(client, directory(tmp_path, "tmp/browser-previews/electron"))
        work(client, directory(tmp_path, "electron-dev"))
        work(client, directory(tmp_path, "logs"))
        assert len(resource(client, "/workspaces")["items"]) == 3


@pytest.mark.parametrize("mode", ["default", "custom", "explicit_local", "unrelated_override"])
def test_only_default_studio_profiles_reserve_the_roaming_connection_file(
    tmp_path, monkeypatch, mode
):
    local = directory(tmp_path, "local")
    roaming = directory(tmp_path, "roaming")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.delenv("STUDIO_PROFILE_DIR", raising=False)
    home = directory(local, "dev.zeekagent.studio")
    settings = directory(roaming, "dev.zeekagent.studio")
    if mode == "custom":
        home = directory(tmp_path, "custom/dev.zeekagent.studio")
    if mode == "unrelated_override":
        monkeypatch.setenv("STUDIO_PROFILE_DIR", str(directory(tmp_path, "other")))
    elif mode != "default":
        monkeypatch.setenv("STUDIO_PROFILE_DIR", str(home))
    (settings / "connection.json").write_text("{}", encoding="utf-8")
    uses_roaming = mode in ("default", "unrelated_override")
    with native_client(home / "core-dev") as client:
        work(client, settings, 403 if uses_roaming else 201)
        if uses_roaming:
            work(client, directory(settings, "project"))
        assert len(resource(client, "/workspaces")["items"]) == 1


def test_custom_studio_profile_blocks_reassociation_through_a_canonical_alias(tmp_path):
    home = directory(tmp_path, "custom")
    directory(home, "logs").joinpath("core-dev.log").touch()
    directory(home, "electron-dev")
    preview = directory(home, "tmp/browser-previews/electron-dev")
    with native_client(home / "core-dev") as client:
        project = work(client, directory(home, "tmp/project"))
        key = "/workspaces/" + project["id"]
        post(
            client,
            key + "/reassociate",
            {"root_path": str(preview / ".." / "ELECTRON-DEV")},
            headers={"If-Match": f'"{project["version"]}"'},
            status=403,
        )
        assert resource(client, key)["root_path"] == project["root_path"]


def test_a_reserved_preview_directory_cannot_be_created_by_hyperagent(tmp_path, monkeypatch):
    home = directory(tmp_path, "custom")
    monkeypatch.setenv("STUDIO_PROFILE_DIR", str(home))
    folder = directory(home, "tmp/browser-previews") / "electron"
    with native_client(home / "core") as client:
        epoch = configure(client, enabled=True)
        receipt = submit(client, epoch, f'Create an empty workspace at "{folder}".')
        attempt = entry(client, receipt)
        assert attempt["status"] == "failed" and attempt["reason"] == "service_storage"
        register(client, epoch, receipt, folder, create=True, status=403)
        assert not folder.exists() and not resource(client, "/workspaces")["items"]


def test_junctions_cannot_change_the_classification_of_a_reserved_path(tmp_path):
    from _winapi import CreateJunction

    home = directory(tmp_path, "dev.zeekagent.studio")
    browser = directory(home, "tmp/browser-previews/electron")
    public = directory(home, "permitted")
    inward = home / "linked-browser"
    outward = browser / "linked-workspace"
    CreateJunction(str(browser), str(inward))
    CreateJunction(str(public), str(outward))
    with native_client(home / "core-dev") as client:
        work(client, inward, 403)
        work(client, outward, 403)
        work(client, public)


def test_an_old_registration_does_not_grant_access_to_an_active_browser(tmp_path, monkeypatch):
    home = directory(tmp_path, "custom")
    profile = home / "core"
    folder = directory(home, "tmp/browser-previews/electron")
    with native_client(profile) as client:
        registered = work(client, folder)
    monkeypatch.setenv("STUDIO_PROFILE_DIR", str(home))
    with native_client(profile) as client:
        path = API + f"/workspaces/{registered['id']}/preview"
        result = client.get(path, params={"path": "."})
        assert result.status_code == 403
        assert not result.json().get("entries")


def test_local_workspace_import_does_not_open_a_private_preview_as_a_package(tmp_path):
    home = directory(tmp_path, "dev.zeekagent.studio")
    preview = directory(home, "tmp/browser-previews/electron/worker")
    with native_client(home / "core") as client:
        target = work(client, directory(home, "imports"))
        response = post(
            client,
            f"/workspaces/{target['id']}/imports",
            {"source_ref": {"kind": "local", "path": str(preview)}, "selection": ["skills"]},
            status=403,
        )
        assert response["error"]["code"] == "permission_denied"


def test_public_worktree_cannot_read_git_metadata_from_the_studio_browser(tmp_path):
    home = directory(tmp_path, "dev.zeekagent.studio")
    with native_client(home / "core-dev") as client:
        for private in (False, True):
            parent = "tmp/browser-previews/electron" if private else "repos"
            source = directory(home, parent + "/source")
            project = directory(home, "checkout-" + parent.split("/")[0])
            subprocess.run(
                [r"C:\Program Files\Git\mingw64\bin\git.exe", "init", "-q"],
                cwd=source,
                env={
                    "SystemRoot": os.environ["SystemRoot"],
                    "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "NUL",
                },
                check=True,
                capture_output=True,
                timeout=10,
            )
            info = directory(source, ".git/worktrees/checkout")
            link = project / ".git"
            link.write_text(f"gitdir: {info.as_posix()}\n", encoding="utf-8")
            (info / "gitdir").write_text(link.as_posix() + "\n", encoding="utf-8")
            (info / "commondir").write_bytes(b"../..\n")
            (info / "HEAD").write_bytes((source / ".git/HEAD").read_bytes())
            workspace = work(client, project)
            result = client.get(API + f"/workspaces/{workspace['id']}/git-changes")
            assert result.status_code == (403 if private else 200), result.json()
