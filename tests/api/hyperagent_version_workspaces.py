"""Deterministic model transport for three workspaces with real files, validation and Chromium."""

import json
from contextlib import asynccontextmanager

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from tests.api.test_hyperagent_browser_delivery import (
    FIXED,
    JOINT,
    PAGE,
    SERVICE,
    WEB_CHECK,
    check,
    formal_report,
    scenario,
)
from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import dispatch_service
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


def tool(name, **args):
    return tool_stream([(name, args)])


def write_owned(path, value):
    observed = yield tool("read_file", path=path)
    result = yield tool("write_file", path=path, content=value, expected_digest=observed["digest"])
    assert "error" not in result, result


def receive():
    page = yield tool("list_handoffs")
    assert len(page["items"]) == 1, page
    grant = page["items"][0]["id"]
    adopted = yield tool("read_handoff", handoff_id=grant)
    return grant, adopted["text"]


class VersionedWorkspaces:
    names = ("Prepare edition data", "Publish the edition service", "Verify the edition page")
    paths = (
        ["edition.txt", "check.cjs"],
        ["ledger.py", "api_check.py"],
        ["service.py", "index.html", "adapter.js", "page-check.cjs"],
    )

    def __init__(self, root):
        self.roots = [root / name / "project" for name in ("dataset", "service", "page")]
        self.requirements = [
            f'Check the dataset in "{self.roots[0]}".',
            f'Check the service in "{self.roots[1]}".',
            f'Check the page in "{self.roots[2]}".',
            JOINT,
        ]
        self.proposals = [
            dict(outcome=title, workspace_reference=str(directory))
            for title, directory in zip(self.names, self.roots, strict=True)
        ]
        self.claims = [
            dict(
                input_revision=1,
                quote=value,
                owner_index=min(i, 2),
                participant_indices=[i] if i < 3 else [0, 1, 2],
            )
            for i, value in enumerate(self.requirements)
        ]
        self.edition = 1
        self.reads_data = True
        self.skip_service_delivery = False
        self.scripts = {}
        self.formal = {}
        self.reviewing = None
        self.errors = []
        self.independent = root / "unrelated" / "project"

    @asynccontextmanager
    async def service(self, data, browser, secret):
        def plan(prompt):
            if "Perform the independent review" in prompt:
                return {
                    "summary": "Independent work",
                    "dependencies": [],
                    "proposals": [
                        {
                            "outcome": "Independent work",
                            "workspace_reference": str(self.independent),
                        }
                    ],
                }
            return None

        with loopback_listener() as listener:
            async with (
                dispatch_service(
                    data,
                    self.proposals,
                    dependencies=[link(0, 1, "Edition"), link(1, 2, "Ledger service")],
                    source_assignments=self.claims,
                    main_reply=self.reply,
                    browser_host_secret=secret,
                    port=listener.getsockname()[1],
                    planning_reply=plan,
                ) as (app, client, *_),
                paired_browser(app, browser, secret, listener),
            ):
                yield app, client

    def initial_files(self):
        files = (
            {
                "edition.txt": "Unpublished",
                "check.cjs": (
                    "const text = require('fs').readFileSync('edition.txt','utf8');\n"
                    "const labels = ['Dock ledger 73', 'East quay 94'];\n"
                    "require('assert/strict').ok(labels.includes(text));\n"
                ),
            },
            {
                "ledger.py": "# Pending service.\n",
                "api_check.py": (
                    "import io, json\nfrom ledger import LABEL, application\n"
                    "def call(method,path,body):\n"
                    "    env={'PATH_INFO':path,'REQUEST_METHOD':method}\n"
                    "    env['wsgi.input'] = io.BytesIO(json.dumps(body).encode())\n"
                    "    result = application(env, lambda status, headers: None)\n"
                    "    return json.loads(b''.join(result))\n"
                    "created=call('POST','/records',{'name':LABEL})\n"
                    "assert call('GET','/records/'+created['record_id'],{})['name']==LABEL\n"
                ),
            },
            {
                "service.py": "# Pending adoption.\n",
                "index.html": "<title>Pending</title>",
                "adapter.js": FIXED,
                "page-check.cjs": WEB_CHECK,
            },
        )
        for root, items in zip(self.roots, files, strict=True):
            for path, contents in items.items():
                (root / path).write_text(contents, encoding="utf-8")

    def execute(self, side):
        inputs = self.paths[side]
        label = "Dock ledger 73" if self.edition == 1 else "East quay 94"
        if side == 0:
            yield from write_owned("edition.txt", label)
            local = yield check("node", ["check.cjs"], inputs, mode=None)
        elif side == 1:
            adopted = label
            if self.reads_data:
                _, adopted = yield from receive()
            assert adopted == label
            code = (
                "LABEL = "
                + json.dumps(adopted)
                + "\n"
                + SERVICE.replace(
                    'records["7"] = json.load(environ["wsgi.input"])',
                    'record = json.load(environ["wsgi.input"])\n'
                    '        if record.get("name") != LABEL:\n'
                    '            start_response("422 Unprocessable Entity", '
                    '[("Content-Type","application/json")])\n'
                    '            return [b"{}"]\n'
                    '        records["7"] = record',
                )
            )
            yield from write_owned("ledger.py", code)
            local = yield check("python", ["api_check.py"], inputs, mode=None)
        else:
            grant, code = yield from receive()
            assert code.startswith("LABEL = " + json.dumps(label))
            yield from write_owned("service.py", code)
            yield from write_owned("index.html", PAGE.replace("Dock ledger 73", label))
            local = yield check("node", ["page-check.cjs"], inputs, mode=None)
        assert local.get("exit_code") == 0, local
        evidence = {self.requirements[side]: local["process_id"]}
        if side == 2:
            recipe = scenario(grant, inputs)
            recipe["calls"][4]["arguments"]["text"] = label
            actual = yield tool("run_browser", **recipe)
            assert actual.get("exit_code") == 0, actual
            evidence[JOINT] = actual["process_id"]
        self.reviewing = side
        self.formal[side] = formal_report(inputs, evidence)
        yield tool("submit_verification", **self.formal[side])

    async def reply(self, body):
        try:
            messages = body["messages"]
            if "Perform the independent review" in json.dumps(messages):
                return chat_stream()
            if schema_name(body) == "VerificationReport":
                side = self.reviewing
                if not any(m["role"] == "tool" for m in messages):
                    return tool("read_file", path=self.paths[side][0])
                return json_stream(self.formal[side]["report"])
            prompt = json.dumps(messages)
            side = next(i for i, name in enumerate(self.names) if name in prompt)
            if side == 1 and self.skip_service_delivery:
                return chat_stream()
            identity = self.edition, side
            if identity not in self.scripts:
                if self.edition == 2 and side in (1, 2):
                    assert "Dock ledger 73" not in prompt, (
                        "Old handoff text leaked into the fresh turn"
                    )
                script = self.scripts[identity] = self.execute(side)
                return next(script)
            tools = [m["content"] for m in messages if m["role"] == "tool"]
            value = tools[-1] if tools else "{}"
            if isinstance(value, list):
                value = next(block["text"] for block in value if block.get("type") == "text")
            last = json.JSONDecoder().raw_decode(value)[0] if value.startswith("{") else {}
            try:
                return self.scripts[identity].send(last)
            except StopIteration:
                return chat_stream()
        except Exception as error:
            self.errors.append((type(error).__name__, str(error)))
            raise
