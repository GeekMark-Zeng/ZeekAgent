"""A native edit witness includes every visible editable field and its restored values."""

import pytest

from tests.integrations.test_native_browser_sdk import execute
from tests.integrations.test_native_browser_sdk import pytestmark as pytestmark

HTML = """<!doctype html><form id="edit">
<input id="name"><input id="stock" type="number">
<input type="hidden" value="internal"><input readonly value="readonly">
<input disabled value="disabled"><button id="save">Save</button></form>
<script>
const saved = JSON.parse(localStorage.getItem('record') || '{"name":"Tea","stock":5}');
nameField = document.querySelector('#name'); stockField = document.querySelector('#stock');
nameField.value = saved.name; stockField.value = saved.stock;
document.querySelector('form').onsubmit = event => {
event.preventDefault(); localStorage.setItem('record', JSON.stringify({
name: nameField.value, stock: REPLACEMENT
}));};
</script>"""


@pytest.mark.parametrize(
    "defect", ["none", "ignored", "omitted", "unchanged", "scripted", "lowered_expectation"]
)
async def test_form_witness_rejects_ignored_or_unexercised_editable_values(tmp_path, defect):
    fields = [
        {"target": "#name", "type": "textbox", "value": "Coffee"},
        {"target": "#stock", "type": "textbox", "value": "9"},
    ]
    expected = [{"target": "#name", "value": "Coffee"}, {"target": "#stock", "value": "9"}]
    if defect == "lowered_expectation":
        expected[1]["value"] = "5"
    calls = [
        {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
        {"tool": "browser_begin_form_edit", "arguments": {"target": "#edit"}},
    ]
    if defect == "scripted":
        calls.append(
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => {document.querySelector('#name').value='Coffee';"
                    "document.querySelector('#stock').value='9';}"
                },
            }
        )
    else:
        calls.append(
            {
                "tool": "browser_fill_form",
                "arguments": {"fields": fields[:1] if defect == "unchanged" else fields},
            }
        )
    calls.extend(
        [
            {"tool": "browser_click", "arguments": {"target": "#save"}},
            {"tool": "browser_reload", "arguments": {}},
            {
                "tool": "browser_verify_form_values",
                "arguments": {
                    "target": "#edit",
                    "fields": expected[:1] if defect == "omitted" else expected,
                },
            },
        ]
    )
    result, report, _ = await execute(
        tmp_path,
        calls,
        html=HTML.replace(
            "REPLACEMENT",
            "saved.stock"
            if defect in {"ignored", "lowered_expectation"}
            else "Number(stockField.value)",
        ),
    )
    assert result.exit_code == (0 if defect == "none" else 1), report
    assert report["assertions"] == (1 if defect == "none" else 0)
    assert report["steps"][-1]["status"] == ("success" if defect == "none" else "error")
    if defect != "none":
        assert "form" in report["error"].lower() or "field" in report["error"].lower()


async def test_native_input_can_remove_its_control_without_observation_changing_the_action_result(
    tmp_path,
):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_type", "arguments": {"target": "#name", "text": "changed"}},
            {"tool": "browser_verify_element_hidden", "arguments": {"target": "#name"}},
        ],
        html='<input id="name" oninput="this.remove()">',
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1


async def test_radio_options_are_one_editable_choice_and_multi_select_preserves_all_values(
    tmp_path,
):
    html = (
        '<form id="edit"><input type="radio" name="choice" id="a" value="A" checked>'
        '<input type="radio" name="choice" id="b" value="B">'
        '<input type="radio" name="choice" id="c" value="C">'
        '<select id="tags" multiple><option selected>A</option><option>B</option>'
        "<option>C</option></select></form>"
    )
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_begin_form_edit", "arguments": {"target": "#edit"}},
            {
                "tool": "browser_fill_form",
                "arguments": {"fields": [{"target": "#b", "type": "radio", "value": True}]},
            },
            {
                "tool": "browser_select_option",
                "arguments": {"target": "#tags", "values": ["B", "C"]},
            },
            {
                "tool": "browser_verify_form_values",
                "arguments": {
                    "target": "#edit",
                    "fields": [
                        {"target": "#b", "value": "B"},
                        {"target": "#tags", "value": ["B", "C"]},
                    ],
                },
            },
        ],
        html=html,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1


async def test_unnamed_radio_controls_remain_independent_editable_fields(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_begin_form_edit", "arguments": {"target": "#edit"}},
            {
                "tool": "browser_fill_form",
                "arguments": {
                    "fields": [
                        {"target": "#a", "type": "radio", "value": True},
                        {"target": "#b", "type": "radio", "value": True},
                    ]
                },
            },
            {
                "tool": "browser_verify_form_values",
                "arguments": {
                    "target": "#edit",
                    "fields": [{"target": "#a", "value": True}, {"target": "#b", "value": True}],
                },
            },
        ],
        html='<form id="edit"><input type="radio" id="a"><input type="radio" id="b"></form>',
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1
