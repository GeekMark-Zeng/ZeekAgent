"""Read-only file previews are scoped to the registered directory."""

import base64
import os

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_change_views import register


async def test_browse_workspace_lists_one_level_and_previews_passive_content(client, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / ".git").mkdir()
    folder = project / "src"
    folder.mkdir()
    (folder / "page.html").write_bytes(b"<script>example()</script>")
    (project / "large.txt").write_bytes(b"abc" * 100_000)
    (project / "data.bin").write_bytes(b"\x00\xff")
    png = b"\x89PNG\r\n\x1a\nexample"
    (project / "image.png").write_bytes(png)
    workspace = await register(client, project)
    url = f"/api/v1/workspaces/{workspace}/preview"
    page = (await client.get(url, params={"limit": 2})).json()
    assert page["entries"] == [
        {"path": "src", "kind": "directory"},
        {"path": "data.bin", "kind": "file"},
    ]
    tail = (await client.get(url, params={"offset": page["next_offset"]})).json()
    assert [entry["path"] for entry in tail["entries"]] == ["image.png", "large.txt"]
    assert (await client.get(url, params={"path": "src/page.html"})).json()[
        "text"
    ] == "<script>example()</script>"
    large = (await client.get(url, params={"path": "large.txt"})).json()
    assert large["truncated"] and 0 < len(large["text"]) < 300_000
    assert (await client.get(url, params={"path": "data.bin"})).json()["kind"] == "binary"
    image = (await client.get(url, params={"path": "image.png"})).json()
    assert image["media_type"] == "image/png" and base64.b64decode(image["content_base64"]) == png


async def test_workspace_preview_rejects_escape_metadata_and_replaced_roots(client, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    workspace = await register(client, project)
    url = f"/api/v1/workspaces/{workspace}/preview"
    for path in ("../outside.txt", outside.as_posix(), ".git/config", "file.txt:stream"):
        assert (await client.get(url, params={"path": path})).status_code == 403
    os.link(outside, project / "hardlink")
    assert (await client.get(url, params={"path": "hardlink"})).status_code == 403
    try:
        os.symlink(outside, project / "link")
    except OSError:
        pass  # Windows may deny unprivileged symlink creation.
    else:
        assert (await client.get(url, params={"path": "link"})).status_code == 403
        assert all(item["path"] != "link" for item in (await client.get(url)).json()["entries"])
    project.rename(tmp_path / "original")
    project.mkdir()
    assert (await client.get(url)).status_code == 409
