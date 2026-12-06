"""Use live control labels and CSS viewport geometry in the paired Chromium host."""

import json

import pytest

from tests.integrations.test_electron_browser_preparation import browser_workspace
from tests.integrations.test_electron_browser_preparation import pytestmark as pytestmark


def action(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


async def test_select_by_label_uses_the_live_value_of_a_new_option(tmp_path):
    async with browser_workspace(tmp_path, isolated_pages=True) as (_, verify, _, _):
        (tmp_path / "snapshot/index.html").write_text(
            "<!doctype html><button id='add'>Add</button><select id='task'></select>"
            "<output id='result'></output>"
            "<script>add.onclick=()=>{const value='generated-'+Date.now();"
            "task.add(new Option('Choose a task',''));"
            "task.add(new Option('Build later','Build'));"
            "task.add(new Option('Build',value));"
            "task.onchange=()=>result.textContent=task.value===value?'Selected Build':'Wrong task';"
            "}</script>",
            encoding="utf-8",
        )
        result = await verify(
            "dynamic-option",
            calls=[
                action("browser_click", target="#add"),
                action("browser_select_option", target="#task", labels=["Build"]),
                action("browser_verify_text_visible", text="Selected Build"),
            ],
        )
    report = json.loads(result.stdout)
    assert result.exit_code == 0, report
    assert json.loads(report["steps"][2]["text"])["selected_values"][0].startswith("generated-")
    assert report["assertions"] == 1 and report["security"]["isolated_session"]


async def test_select_by_label_rejects_duplicate_labels(tmp_path):
    async with browser_workspace(tmp_path, isolated_pages=True) as (_, verify, _, _):
        (tmp_path / "snapshot/index.html").write_text(
            "<!doctype html><select id='task'><option value=''>Choose</option>"
            "<option value='task-a'>Build</option><option value='task-b'>Build</option></select>",
            encoding="utf-8",
        )
        result = await verify(
            "duplicate-labels",
            calls=[action("browser_select_option", target="#task", labels=["Build"])],
        )
    report = json.loads(result.stdout)
    assert result.exit_code == 1
    assert "matches more than one option" in report["error"]
    assert "task-a" in report["error"] and "task-b" in report["error"]
    assert report["assertions"] == 0


async def test_unavailable_option_value_reports_the_live_label_and_value(tmp_path):
    async with browser_workspace(tmp_path, isolated_pages=True) as (_, verify, _, _):
        (tmp_path / "snapshot/index.html").write_text(
            "<!doctype html><select id='task'><option value=''>Choose</option>"
            "<option value='opaque-738'>Build</option></select>",
            encoding="utf-8",
        )
        result = await verify(
            "missing-option",
            calls=[action("browser_select_option", target="#task", values=["guessed-id"])],
        )
    report = json.loads(result.stdout)
    assert result.exit_code == 1
    assert '"label":"Build"' in report["error"]
    assert '"value":"opaque-738"' in report["error"]
    assert report["assertions"] == 0


async def measure_scrollbar_layout(tmp_path, *, width, probe):
    async with browser_workspace(tmp_path, isolated_pages=True) as (_, verify, _, _):
        (tmp_path / "snapshot/index.html").write_text(
            "<!doctype html><style>html{overflow-y:scroll}"
            "html::-webkit-scrollbar{width:15px}body{margin:0}"
            f"main{{height:1200px;width:{width}}}</style><main>Board</main>",
            encoding="utf-8",
        )
        result = await verify(
            "scrollbar-layout",
            calls=[action("browser_resize", width=390, height=844), probe],
        )
    return result, json.loads(result.stdout)


async def test_viewport_check_accepts_scrollbar_without_horizontal_overflow(tmp_path):
    result, report = await measure_scrollbar_layout(
        tmp_path,
        width="100%",
        probe=action("browser_check_viewport", width=390, height=844, no_horizontal_overflow=True),
    )
    assert result.exit_code == 0, report
    assert json.loads(report["steps"][1]["text"])["viewport_width"] == 390
    geometry = json.loads(report["steps"][2]["text"])
    assert geometry["viewport_width"] == 390
    assert geometry["document_client_width"] == geometry["document_scroll_width"] == 375
    assert report["assertions"] == 0


async def test_viewport_check_rejects_document_wider_than_its_client_area(tmp_path):
    result, report = await measure_scrollbar_layout(
        tmp_path,
        width="390px",
        probe=action("browser_check_viewport", width=390, height=844, no_horizontal_overflow=True),
    )
    assert result.exit_code == 1
    assert "document has horizontal overflow" in report["error"]
    assert '"document_client_width":375' in report["error"]
    assert '"document_scroll_width":390' in report["error"]
    assert report["assertions"] == 0


async def test_failed_expression_retains_the_css_geometry_without_changing_the_verdict(tmp_path):
    result, report = await measure_scrollbar_layout(
        tmp_path,
        width="100%",
        probe=action(
            "browser_verify_expression",
            function="() => document.documentElement.scrollWidth === innerWidth",
            expected=True,
        ),
    )
    assert result.exit_code == 1
    assert "explicit expected value" in report["error"]
    assert '"viewport_width":390' in report["error"]
    assert '"document_client_width":375' in report["error"]
    assert '"document_scroll_width":375' in report["error"]


@pytest.mark.parametrize(
    ("names", "error"),
    [
        (["Remove A to B", "Remove B to C"], None),
        (["Remove B to C", "Remove A to B"], "position 1"),
        (["Remove A to C", "Remove B to C"], '"Remove A to C"'),
        (["Remove A to B"], "Expected 1 visible button"),
    ],
)
async def test_list_assertion_checks_exact_visible_accessible_names(tmp_path, names, error):
    async with browser_workspace(tmp_path, isolated_pages=True) as (_, verify, _, _):
        (tmp_path / "snapshot/index.html").write_text(
            "<!doctype html><ul id='connections'>"
            "<li>A<span aria-hidden='true'>&rarr;</span>B"
            "<button aria-label='Remove A to B'>x</button></li>"
            "<li>B<span aria-hidden='true'>&rarr;</span>C"
            "<button aria-label='Remove B to C'>x</button></li>"
            "<li hidden><button aria-label='Remove A to C'>x</button></li></ul>"
            "<button aria-label='Remove A to C'>x</button>",
            encoding="utf-8",
        )
        result = await verify(
            "visible-connection-names",
            calls=[
                action(
                    "browser_verify_list_visible",
                    target="#connections",
                    item_role="button",
                    items=names,
                )
            ],
        )
    report = json.loads(result.stdout)
    if error is None:
        assert result.exit_code == 0, report
        assert report["assertions"] == 1 and report["security"]["isolated_session"]
    else:
        assert result.exit_code == 1
        assert error in report["error"]
        assert report["assertions"] == 0
