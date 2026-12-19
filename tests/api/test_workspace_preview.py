"""Read-only file previews are scoped to the registered directory."""

import base64
import os

import pytest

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


async def test_full_preview_pages_reach_the_tail_without_returning_the_whole_file(client, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    content = ("const value = 42;\n" * 30_000) + "last_line\n"
    (project / "large.js").write_text(content, encoding="utf-8")
    workspace = await register(client, project)
    url = f"/api/v1/workspaces/{workspace}/preview"
    query = {"path": "large.js", "full": True}
    response = await client.get(url, params=query)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["kind"] == "text" and not data["truncated"]
    assert data["text"] is None
    page = data["page"]
    assert page["total_rows"] == 30_002
    assert len(page["rows"]) == page["page_size"] == 64
    assert len(response.content) < 128 * 1024
    last = await client.get(
        url, params={**query, "document_id": page["document_id"], "offset": 30_000}
    )
    assert last.status_code == 200, last.text
    assert [(row["number"], row["content"]) for row in last.json()["page"]["rows"]] == [
        (30_001, "last_line"),
        (30_002, ""),
    ]
    assert (await client.get(url, params={**query, "offset": 64})).status_code == 422


async def test_full_preview_tokens_bind_the_path_and_file_version(client, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "one.txt"
    source.write_text("original\n")
    (project / "two.txt").write_text("different\n")
    workspace = await register(client, project)
    url = f"/api/v1/workspaces/{workspace}/preview"
    query = {"path": "one.txt", "full": True}
    first = (await client.get(url, params=query)).json()
    token = first["page"]["document_id"]
    for path, status in (("two.txt", 409), ("../outside.txt", 403), (".git/config", 403)):
        assert (
            await client.get(url, params={**query, "path": path, "document_id": token})
        ).status_code == status
    source.write_text("changed\n")
    assert (await client.get(url, params={**query, "document_id": token})).status_code == 409
    fresh = (await client.get(url, params=query)).json()
    assert fresh["page"]["rows"][0]["content"] == "changed"
    assert fresh["page"]["document_id"] != token


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-32"])
async def test_full_preview_preserves_unicode_empty_lines_and_long_line_segments(
    client, tmp_path, encoding
):
    project = tmp_path / "project"
    project.mkdir()
    long = "\u00e9\U0001f680" * 4000
    (project / "encoded.txt").write_bytes(("\r\n" + long + "\r\ntail").encode(encoding))
    workspace = await register(client, project)
    response = await client.get(
        f"/api/v1/workspaces/{workspace}/preview", params={"path": "encoded.txt", "full": True}
    )
    assert response.status_code == 200, response.text
    rows = response.json()["page"]["rows"]
    assert rows[0]["number"] == 1 and rows[0]["content"] == ""
    assert "".join(row["content"] for row in rows if row["number"] == 2) == long
    assert any(row["continuation"] for row in rows)
    assert all(len(row["content"]) <= 2048 for row in rows)
    assert rows[-1]["number"] == 3 and rows[-1]["content"] == "tail"
