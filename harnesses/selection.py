"""Project already admitted tool names into a request using the frozen harness policy."""

import re

from zeekagent.domain.runs import RunConfiguration
from zeekagent.harnesses import minimal, standard
from zeekagent.harnesses.facts import SelectionFacts

CORE = frozenset(
    {
        "read_file",
        "list_directory",
        "search_content",
        "write_file",
        "edit_file",
        "run_shell",
        "search_tools",
        "read_artifact",
        "manage_context",
        "ask_user",
        "submit_verification",
        "report_to_coordinator",
        "report_agent_blocked",
        "list_handoffs",
        "read_handoff",
    }
)
BROWSER = re.compile(
    r"\b(browser|playwright|chromium|viewport|webkit|responsive|website|html|frontend|page|ui)\b"
    r"|\u6d4f\u89c8\u5668|\u7a84\u5c4f|\u7f51\u9875|\u54cd\u5e94\u5f0f|\u524d\u7aef|\u89c6\u53e3"
    r"|\u9875\u9762|\u754c\u9762",
    re.I,
)
REMOVAL = re.compile(
    r"\b(?:delet(?:e|ing|ion)|remov(?:e|ing|al)|rename)s?\b|\u5220\u9664|\u79fb\u9664", re.I
)
WEB = re.compile(r"\bweb (?:search|research)|https?://|\u8054\u7f51|\u7f51\u4e0a", re.I)
OFFLINE = re.compile(
    r"\b(?:no|without|do not|don't|avoid|skip) (?:any |a |using )*web (?:search|research)\b"
    r"|(?:\u65e0\u9700|\u4e0d\u9700\u8981|\u4e0d\u53ef|\u4e0d\u8981|\u4e0d\u7528|\u7981\u6b62|\u4e0d)"
    r"[ \t]*(?:\u8054\u7f51|\u4e0a\u7f51)",
    re.I,
)


def removal_check(config: RunConfiguration) -> bool:
    """A configured review can specify the operation even when the turn says 'continue'."""
    verification = config.pipeline.get("verification")
    if not isinstance(verification, dict) or not verification.get("enabled", True):
        return False
    checks = verification.get("checks")
    return isinstance(checks, list) and any(
        isinstance(check, dict)
        and check.get("enabled", True)
        and REMOVAL.search(str(check.get("instructions") or ""))
        for check in checks
    )


def select(facts: SelectionFacts) -> set[str]:
    selected = set(CORE)
    # Previously admitted multi-agent runs keep their original recovery controls.
    if not facts.policy.single_agent:
        standard.select(facts, selected)
    if facts.policy.sim:
        minimal.select(facts, selected)
    if facts.browser or BROWSER.search(facts.text):
        selected.add("run_browser")
    if re.search(r"\bgit\b", facts.text, re.I):
        selected.update({"git_status", "git_log", "git_diff"})
    if facts.recent.intersection({"run_shell", "get_process", "stop_process"}):
        selected.update({"get_process", "stop_process"})
    if facts.loaded_skills:
        selected.add("use_skill")
    if REMOVAL.search(facts.text) or facts.removal:
        selected.add("delete_file")
    if WEB.search(OFFLINE.sub(" ", facts.text)):
        selected.update({"web_fetch", "web_search"})
    selected.update(re.findall(r"[\w-]+", facts.text))
    selected.update(facts.recent)
    return selected.intersection(facts.available)
