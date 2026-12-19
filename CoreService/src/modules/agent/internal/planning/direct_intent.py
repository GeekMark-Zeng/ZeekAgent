"""Conservative complete requests that need no independent classification call."""

import re
from typing import Any

from zeekagent.domain.acceptance_outcomes import UserOutcome
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.agent.internal.verification.verification_routes import sensitive_path

CONVERSATION = "Answer a literal conversation question using the available history."
READ = "Inspect and explain the named text source without executing or changing anything."
LABEL = "Verify a single, explicitly requested literal replacement."
DOCUMENT = "Verify the exact new document and its requested literal content."
_SELF = {"who are you", "what can you do", "\u4f60\u662f\u8c01", "\u4f60\u80fd\u505a\u4ec0\u4e48"}
_PREVIOUS = re.compile(
    r"(?:please )?(?:explain|summarize|clarify) (?:the |your )?(?:last|previous) "
    r"(?:answer|message|reply|result|response|plan|point)"
    r"|(?:\u8bf7)?(?:\u89e3\u91ca|\u603b\u7ed3|\u7b80\u8ff0)(?:\u4e00\u4e0b)?"
    r"(?:\u4f60)?(?:\u4e0a\u4e00\u6761|\u4e0a\u4e00\u8f6e|\u521a\u624d)"
    r"(?:\u7684)?(?:\u7b54\u590d|\u7ed3\u679c|\u56de\u590d|\u65b9\u6848|\u56de\u7b54)"
)
_FILE = r"(?:[\w-]{1,64}/){0,5}[\w-]{1,90}\.(?:md|txt|rst|js|ts|tsx|jsx|py|css|html|htm)"
_COMPARE = re.compile(
    rf"(?:(?:please )?compare +|(?:\u8bf7)?(?:\u6bd4\u8f83|\u5bf9\u6bd4) *)"
    rf"(?P<left>{_FILE})(?: +(?:and|with) +| *[\u548c\u4e0e] *)(?P<right>{_FILE})",
    re.I,
)
_INSPECTION = re.compile(
    r"(?:(?:please )?(?:read and (?:summarize|explain)|summarize|explain|read) "
    r"|(?:\u8bf7)?(?:\u9605\u8bfb|\u8bfb\u53d6|\u603b\u7ed3|\u89e3\u91ca)(?:\u4e00\u4e0b)? *)"
    rf"(?P<path>{_FILE})"
    r"(?: and (?:summarize|explain) it|"
    r" *(?:\u5e76)?(?:\u603b\u7ed3|\u89e3\u91ca)(?:\u5185\u5bb9)?)?",
    re.I,
)
_WORD = r"""["'\u201c\u2018\u300c][\w -]{1,48}["'\u201d\u2019\u300d]"""
_CREATE_DOCUMENT = re.compile(
    rf"(?:(?:please )?create +(?P<en>{_FILE}) +with (?:the )?text +"
    rf"|(?:\u8bf7)?(?:\u521b\u5efa|\u65b0\u5efa) *(?P<zh>{_FILE}) *[,\uff0c] *\u5185\u5bb9\u4e3a *)"
    r'(?P<quoted>"[\w -]{1,96}"|\u201c[\w -]{1,96}\u201d)',
    re.I,
)
_REPLACEMENT = re.compile(
    rf"(?:in (?P<en>{_FILE}),? (?:change|replace) "
    rf"(?:the (?:button )?label )?{_WORD} (?:to|with) {_WORD}"
    rf"|(?:\u8bf7)?(?:\u5c06|\u628a) *(?P<zh>{_FILE}) *(?:\u4e2d|\u91cc)(?:\u7684)?"
    rf"(?:\u6309\u94ae)?(?:\u6587\u6848|\u6587\u5b57|\u6807\u7b7e)? *{_WORD} *"
    rf"(?:\u66ff\u6362\u4e3a|\u6539\u4e3a|\u6539\u6210) *{_WORD})",
    re.I,
)
_RISKY = re.compile(
    r"isolat|sandbox|role|auth|admin|access|permissions?|token|secret|credential|password|"
    r"recover|backup|delet|reset|migrat|payment|test|verif|review|secure|approv|den(y|ied)|"
    r"\u6743\u9650|\u9694\u79bb|\u5bc6\u7801|\u6388\u6743|\u6279\u51c6|\u89e3\u9501|"
    r"\u6062\u590d|\u5220\u9664|\u5ba1\u67e5|\u9a8c\u6536|\u9a8c\u8bc1|\u6d4b\u8bd5",
    re.I,
)


def _sentence(text: str) -> str:
    return text.strip().removesuffix(".").removesuffix("\u3002")


def literal_document(intent: dict[str, Any] | None) -> tuple[str, str, str] | None:
    """Recover the path and text from the frozen request, never the proposed evidence."""
    if not intent or intent.get("reason") != DOCUMENT:
        return None
    outcomes = intent.get("acceptance_outcomes", [])
    if len(outcomes) != 1:
        return None
    text = outcomes[0]["requirement"]
    match = _CREATE_DOCUMENT.fullmatch(_sentence(text))
    if not match:
        return None
    return text, match["en"] or match["zh"], match["quoted"][1:-1]


def direct_decision(text: str, config: RunConfiguration) -> IntentDecision | None:
    policy = config.harness
    if (
        not policy
        or not policy.enables("simplified_execution")
        or config.pipeline.get("intent", "auto") == "always"
        or config.execution_limit
        or config.required_delegations
        or config.agent_ref != "builtin:zeekagent"
        or config.task_binding
        or config.parent_agent_binding
        or config.inline_workflow_guidance
        or config.execution_scope_id
        or config.replay_preview_id
        or (config.verification_policy or {}).get("strategy") == "goal"
        or len(text) > 384
    ):
        return None
    request = _sentence(text)
    question = request.casefold().rstrip("?\uff1f")
    if _PREVIOUS.fullmatch(question) or (policy.sim and question in _SELF):
        return IntentDecision(
            intent="question",
            complexity="simple",
            estimated_files=0,
            needs_verification=False,
            reason=CONVERSATION,
        )
    # Turning off optional classification never skips mandatory workspace scope intake.
    if (
        config.pipeline.get("intent", "auto") != "auto"
        or config.development_epoch != 1
        or _RISKY.search(request)
    ):
        return None
    read = _INSPECTION.fullmatch(request)
    paths = [read["path"]] if read else []
    if not read and policy.single_agent and (pair := _COMPARE.fullmatch(request)):
        paths = [pair["left"], pair["right"]]
    if paths and not any(sensitive_path(path) for path in paths):
        return IntentDecision(
            intent="question",
            complexity="simple",
            estimated_files=len(paths),
            needs_verification=False,
            reason=READ,
        )
    if not policy.sim:
        return None
    create = _CREATE_DOCUMENT.fullmatch(request) if policy.single_agent else None
    edit = create or _REPLACEMENT.fullmatch(request)
    if not edit:
        return None
    path = edit["en"] or edit["zh"]
    suffixes = (".md", ".txt", ".rst") if create else (".md", ".txt", ".rst", ".html", ".htm")
    if sensitive_path(path) or not path.casefold().endswith(suffixes):
        return None
    if create and path.casefold().split("/")[-1] == "claude.md":
        return None
    rendered = path.casefold().endswith((".html", ".htm"))
    return IntentDecision(
        intent="code_change",
        complexity="simple",
        estimated_files=1,
        needs_verification=True,
        reason=DOCUMENT if create else LABEL,
        acceptance_outcomes=[
            UserOutcome(
                requirement=text,
                kind="appearance" if rendered else "documentation",
                viewports=[],
                persistent=False,
            )
        ],
    )
