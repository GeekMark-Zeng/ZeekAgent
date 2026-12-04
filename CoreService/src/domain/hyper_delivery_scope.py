"""Scope an explicit cross-workspace rollup without granting authority from prose."""

import re
from bisect import bisect_left
from pathlib import PurePosixPath, PureWindowsPath

from zeekagent.domain.hyper_batch_orders import batch_report_range
from zeekagent.domain.hyper_source_text import mask_quoted_examples, prose_sentences

_NAME = r'(?:"[^"\r\n]+"|\u201c[^\u201d\r\n]+\u201d|\x60[^\x60\r\n]+\x60|[\w./\\-]{1,200})'
_LOCAL = re.compile(
    rf"\b(?:in|inside|for|at)\s+(?:workspace\s+)?(?P<english>{_NAME})"
    r"(?=\s*[:\uff1a]|\s+(?:implement|build|fix|audit|inspect|verify|test|create|update|review)\b)"
    rf"|(?:\u8bf7\u5728|\u5728|\u8ba9)\s*(?P<chinese>{_NAME})\s*(?=(?:\u4e2d|\u5185)?"
    r"(?:\u5b9e\u73b0|\u5f00\u53d1|\u6784\u5efa|\u68c0\u67e5|\u6838\u5bf9|\u6d4b\u8bd5|\u9a8c\u8bc1|\u4fee\u590d|\u8865\u9f50|\u5b8c\u6210))",
    re.I,
)
_DISPATCH = re.compile(
    r"^\s*(?:(?:please\s+)?(?:dispatch|assign)(?:\s+(?:the\s+)?(?:work|tasks))?(?:\s+now)?"
    r"|(?:\u8bf7)?(?:\u73b0\u5728|\u7acb\u5373|\u5b9e\u9645)?"
    r"(?:\u6d3e\u5de5|\u5206\u6d3e\u4efb\u52a1|\u6d3e\u53d1\u4efb\u52a1))\s*(?:[:\uff1a]|$)",
    re.I,
)
_LOCAL_PERMISSION = re.compile(
    r"(?:both|all|the two) workspaces (?:may|are (?:authorized|permitted) to) read and write "
    r"(?:within|in) their (?:own|respective) directories"
    r"|(?:\u4e24\u4e2a|\u5404\u4e2a|\u6240\u6709|\u8fd9\u4e24\u4e2a|\u5404)\u5de5\u4f5c\u533a(?:\u90fd|\u5747)?(?:\u6388\u6743|\u5141\u8bb8)(?:\u5728)?\u5404\u81ea(?:\u7684)?\u76ee\u5f55(?:\u5185|\u4e2d)\u8bfb\u5199",
    re.I,
)
_ROLLUP = re.compile(
    r"(?:please\s+)?(?:summari[sz]e|consolidate|combine|aggregate)\s+"
    r"(?:(?:both|all|the)\s+workspaces?['\u2019]?\s+|(?:the|their)\s+)?"
    r"(?:delivery\s+|verification\s+|workspace\s+)?(?:results|outcomes|findings)"
    r"(?:\s+(?:from|across|of)\s+(?:both|all|the)\s+workspaces)?"
    r"|(?:\u8bf7)?(?:\u6c47\u603b|\u603b\u7ed3|\u7efc\u5408)(?:(?:\u4e24\u4e2a|\u5404\u4e2a|\u6240\u6709|\u5404|\u8fd9\u4e9b|\u5404\u81ea)(?:\u5de5\u4f5c\u533a)?\u7684?)?"
    r"(?:\u4ea4\u4ed8|\u9a8c\u6536|\u5de5\u4f5c)?(?:\u7ed3\u679c|\u6210\u679c)",
    re.I,
)
_FINAL = re.compile(
    r"(?:(?:and\s+)?(?:then|finally|lastly)\b\s*[,\uff0c]?\s*"
    r"|(?:\u6700\u540e|\u6700\u7ec8)[\uff0c,]?\s*)",
    re.I,
)
_PUNCTUATION = " \t\r\n.;!\u3002\uff1b\uff01"
_WORKSPACES = re.compile(
    r"\b(?:(?:both|two|all|their|multiple|across)\s+workspaces|(?:in|for|at|inside)\s+workspace\s+)"
    r"|(?:[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u591a\u5404\u4e24\u8de8]|\u6240\u6709)(?:\u4e2a)?\u5de5\u4f5c\u533a",
    re.I,
)
_ADDRESSED = re.compile(
    r"^\s*(?:(?:in|inside|for|at|workspace)\s+|@|(?:\u8bf7)?(?:\u5728|\u8ba9))", re.I
)


def is_delivery_rollup(text: str) -> bool:
    body = text.strip(_PUNCTUATION)
    marker = _FINAL.match(body)
    return bool(_ROLLUP.fullmatch(body, marker.end() if marker else 0))


def delivery_scope(text: str) -> list[tuple[int, int, str]]:
    """Return typed coordination spans only when at least two named local tasks are visible."""
    batch = batch_report_range(text)
    if batch:
        return [(batch[0], batch[1], text[batch[0]:batch[1]])]
    protected = mask_quoted_examples(text)
    addresses = [m for m in _LOCAL.finditer(text) if not protected[m.start()].isspace()]
    names = {(m["english"] or m["chinese"]).strip('"\x60\u201c\u201d') for m in addresses}
    if len({name.casefold() for name in names}) < 2:
        return []
    if not _WORKSPACES.search(protected) and not all(
        PurePosixPath(name).is_absolute() or PureWindowsPath(name).is_absolute() for name in names
    ):
        return []
    starts = [m.start() for m in addresses]
    result = []
    for start, stop, end in prose_sentences(text):
        if text[stop:end] in ("?", "\uff1f"):
            continue
        sentence = text[start:stop]
        if command := _DISPATCH.match(sentence):
            result.append(
                (start, end if command.end() == len(sentence) else start + command.end(), "")
            )
        if _LOCAL_PERMISSION.fullmatch(sentence.strip()):
            result.append((start, end, ""))
            continue
        if _ADDRESSED.match(sentence) or bisect_left(starts, start) != bisect_left(starts, stop):
            continue
        left = start + len(sentence) - len(sentence.lstrip())
        if not is_delivery_rollup(text[left:stop]):
            marker = next(
                (
                    m
                    for m in _FINAL.finditer(protected, start, stop)
                    if protected[start : m.start()].rstrip().endswith((",", "\uff0c"))
                    and is_delivery_rollup(text[m.start() : stop])
                ),
                None,
            )
            if marker is None:
                continue
            left = marker.start()
        result.append((left, end, text[left:end].strip()))
    return result
