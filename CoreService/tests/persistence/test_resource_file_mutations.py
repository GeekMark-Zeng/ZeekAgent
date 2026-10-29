"""Resource source intents preserve external edits and survive deletion/publish interruptions."""

import pytest

from tests.persistence.test_configuration_mutations import finalize
from tests.persistence.test_configuration_mutations import journal as journal
from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.files.internal.configuration.atomic_file import bytes_digest
from zeekagent.modules.capabilities.files.internal.configuration.resource_files import resource_path


async def test_resource_delete_replays_without_removing_replacement_content(journal, tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    path = folder / "agent.yaml"
    original = b"name: old"
    path.write_bytes(original)
    await journal.prepare_write(
        "delete-resource",
        tmp_path,
        False,
        "agents/agent.yaml",
        bytes_digest(original),
        None,
        {"deleted": True},
    )

    async def interrupted(transaction, payload):
        raise OSError("Stopped before database publication")

    with pytest.raises(OSError):
        await journal.apply("delete-resource", interrupted)
    assert not path.exists()
    assert (await journal.apply("delete-resource", finalize)).body == {"deleted": True}
    path.write_text("replacement")
    assert (await journal.apply("delete-resource", finalize)).body == {"deleted": True}
    assert path.read_text() == "replacement"


async def test_external_edit_after_preparation_is_preserved(journal, tmp_path):
    folder = tmp_path / "agents"
    folder.mkdir()
    path = folder / "agent.yaml"
    path.write_bytes(b"original")
    await journal.prepare_write(
        "edit-resource",
        tmp_path,
        False,
        "agents/agent.yaml",
        bytes_digest(b"original"),
        b"proposed",
        {},
    )
    path.write_bytes(b"external change")
    with pytest.raises(ServiceError) as error:
        await journal.apply("edit-resource", finalize)
    assert error.value.status_code == 409
    assert path.read_bytes() == b"external change"
    assert (await journal.get("edit-resource"))["state"] == "conflict"


@pytest.mark.parametrize(
    "path", ["../outside.yaml", "/outside.yaml", "agents/../../outside.yaml", "C:/outside.yaml"]
)
def test_resource_paths_cannot_escape_the_explicit_root(tmp_path, path):
    with pytest.raises(ServiceError):
        resource_path(tmp_path, path)
