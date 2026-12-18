"""One offline inventory seed, one independent judge, and a strategy-blind model replay."""

import asyncio
import json
from pathlib import Path

from tests.api.test_hyperagent_browser_delivery import formal_report
from tests.api.test_hyperagent_planning import document
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name

IMPORT = "Fix imports in Harbor."
SAVE = "Save stock across reloads."
PROMPT = f"{IMPORT} {SAVE}"
FILES = ["index.html", "inventory.js"]
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Harbor stock</title>
<h1>Harbor stock</h1><label>Stock JSON <textarea id="rows"></textarea></label>
<button id="apply">Import stock</button><output id="stock"></output><p role="status"></p>
<script src="inventory.js"></script><script>
const output = document.querySelector('#stock');
const statusLine = document.querySelector('[role=status]');
let current = inventory.load(localStorage);
const show = () => { output.textContent = current.map(r => r.id + ':' + r.qty).join(' | '); };
document.querySelector('#apply').onclick = () => {
  try {
    const rows = JSON.parse(document.querySelector('#rows').value);
    current = inventory.importRows(current, rows, localStorage);
    show();
    statusLine.textContent = 'Imported';
  } catch { statusLine.textContent = 'Import rejected'; }
};
show();
</script></html>"""
LOADER = """globalThis.inventory = {
  load(storage) {
    const stored = storage.getItem('harbor-stock');
    return stored === null ? [{id: 'Keel', qty: 2}] : JSON.parse(stored);
  },
"""
BROKEN = (
    LOADER
    + """  importRows(current, rows, storage) {
    storage.setItem('harbor-draft', JSON.stringify(rows));
    return rows;
  }
};
"""
)
FIXED = (
    LOADER
    + """  importRows(current, rows, storage) {
    if (!Array.isArray(rows)) throw Error('Expected a list');
    const merged = new Map(current.map(row => [row.id, row]));
    for (const row of rows) {
      if (!row || typeof row.id !== 'string' || !row.id ||
          !Number.isSafeInteger(row.qty) || row.qty < 0) {
        throw Error('Invalid stock row');
      }
      merged.set(row.id, {id: row.id, qty: row.qty});
    }
    const result = Array.from(merged.values());
    storage.setItem('harbor-stock', JSON.stringify(result));
    return result;
  }
};
"""
)
JUDGE = """
require(process.argv[1]);
const data = new Map();
const store = {getItem: k => data.get(k) ?? null, setItem: (k,v) => data.set(k,v)};
const start = inventory.load(store);
const added = inventory.importRows(start, [{id:'Sail',qty:0}], store);
const updated = inventory.importRows(added, [{id:'Keel',qty:8}], store);
const frozen = JSON.stringify(inventory.load(store));
let rejected = false;
try { inventory.importRows(updated, [{id:'Sail',qty:5},{id:'bad',qty:-1}], store); }
catch { rejected = true; }
const same = (one, two) => JSON.stringify(one) === JSON.stringify(two);
const expected = [{id:'Keel',qty:8},{id:'Sail',qty:0}];
console.log(JSON.stringify({
  keeps_existing: same(added,[{id:'Keel',qty:2},{id:'Sail',qty:0}]),
  updates_by_id: same(updated,expected),
  persists: frozen === JSON.stringify(expected),
  atomic_rejection: rejected && frozen === JSON.stringify(inventory.load(store))
}));
"""


def inventory_configuration(endpoint=None):
    config = document()
    del config["providers"]["second"]
    provider = config["providers"]["first"]["definition"]
    if endpoint is not None:
        provider["base_url"] = endpoint
    provider["model_profiles"][0].update(
        context_window_tokens=1_050_000,
        max_output_tokens=128_000,
        tool_calling=True,
        structured_output=True,
    )
    return config


async def grade(source: Path) -> dict[str, bool]:
    process = await asyncio.create_subprocess_exec(
        "node", "-e", JUDGE, str(source), stdout=asyncio.subprocess.PIPE
    )
    output, _ = await process.communicate()
    assert process.returncode == 0
    return json.loads(output)


def intent(_):
    parsed = decision("code_change")
    parsed["acceptance_outcomes"] = [
        {"requirement": requirement, "kind": "behavior", "persistent": persistent, "viewports": []}
        for requirement, persistent in [(IMPORT, False), (SAVE, True)]
    ]
    return parsed


def scenario(item):
    visible = f"Keel:2 | {item}:0"
    return {
        "entry_path": "index.html",
        "input_paths": FILES,
        "calls": [
            {
                "tool": "browser_type",
                "arguments": {"target": "#rows", "text": json.dumps([{"id": item, "qty": 0}])},
            },
            {"tool": "browser_click", "arguments": {"target": "#apply"}},
            {
                "tool": "browser_verify_text_visible",
                "arguments": {"text": visible},
                "requirement": IMPORT,
            },
            {"tool": "browser_reload", "arguments": {}},
            {
                "tool": "browser_verify_text_visible",
                "arguments": {"text": visible},
                "requirement": SAVE,
            },
        ],
    }


def tool_value(message):
    content = message["content"]
    if isinstance(content, list):
        content = next(block["text"] for block in content if block.get("type") == "text")
    return json.JSONDecoder().raw_decode(content)[0]


def evidence(receipt, item):
    process = receipt["process_id"]
    result = formal_report(FILES, {IMPORT: process, SAVE: process})
    result["report"]["process_ids"] = [process]
    references = {
        r["requirement"]: r["reference"]
        for r in receipt["assertion_references"]
        if r["status"] == "success"
    }
    assert set(references) == {IMPORT, SAVE}
    for observation in result["report"]["acceptance_items"]:
        requirement = observation["requirement"]
        reading = f"Keel:2 | {item}:0"
        observation["evidence"] = f"The visible stock list was {reading}."
        observation["scenario"] = {
            "given": f"Keel has two units and a new {item} has zero.",
            "when": "Import the new item."
            if requirement == IMPORT
            else "Reload after importing the new item.",
            "then": f"The stock list shows {reading}.",
            "observed": reading,
            "oracle": "An import retains existing stock and a reload retains the saved quantities.",
            "assertions": [references[requirement]],
        }
    return result


class InventoryReplay:
    def __init__(self):
        self.step = 0
        self.broken = self.fixed = None
        self.reviews = []
        self.errors = []
        self.output_limits = set()

    async def respond(self, body):
        self.output_limits.add(body.get("max_completion_tokens", body.get("max_tokens")))
        try:
            return self.response(body)
        except (AssertionError, KeyError, ValueError) as error:
            self.errors.append(str(error))
            raise

    def response(self, body):
        messages = body["messages"]
        if "Generate a concise conversation title" in str(messages):
            return json_stream({"title": "Harbor stock"})
        tools = [message for message in messages if message["role"] == "tool"]
        if schema_name(body) == "VerificationReport":
            if not tools:
                return tool_stream([("run_browser", scenario("Mast"))])
            checked = tool_value(tools[-1])
            assert checked.get("exit_code") == 0, checked
            self.reviews.append(checked["process_id"])
            return json_stream(evidence(checked, "Mast")["report"])
        if not body.get("tools"):
            return chat_stream()
        self.step += 1
        compact = any(t["function"]["name"] == "read" for t in body["tools"])
        if self.step == 1:
            return tool_stream([("run_browser", scenario("Bolt"))])
        if self.step == 2:
            self.broken = tool_value(tools[-1])
            assert (
                self.broken.get("exit_code") == 1 and self.broken.get("failed_call_index") == 2
            ), self.broken
            return tool_stream([("read" if compact else "read_file", {"path": "inventory.js"})])
        if self.step == 3:
            source = tool_value(tools[-1])
            return tool_stream(
                [
                    (
                        "write" if compact else "write_file",
                        {
                            "path": "inventory.js",
                            "expected_digest": source["digest"],
                            "content": FIXED,
                        },
                    )
                ]
            )
        if self.step == 4:
            return tool_stream([("run_browser", scenario("Bolt"))])
        if self.step == 5:
            self.fixed = tool_value(tools[-1])
            assert self.fixed.get("exit_code") == 0, self.fixed
            return tool_stream([("submit_verification", evidence(self.fixed, "Bolt"))])
        return chat_stream()
