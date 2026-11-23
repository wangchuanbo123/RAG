"""Small, explainable plans for choosing code retrieval entry points."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class CodeQueryPlan:
    intent: str
    terms: list[str]
    paths: list[str]
    use_graph: bool
    graph_hops: int
    use_agent: bool


_RELATION_TERMS = (
    "调用", "依赖", "影响", "上下游", "调用链", "引用", "继承", "实现了哪些接口",
    "call", "caller", "callee", "depend", "impact", "reference", "inherit",
    "upstream", "downstream",
)
_INVESTIGATION_TERMS = (
    "排查", "排障", "定位原因", "根因", "为什么报错", "为什么失败", "为何失败",
    "为什么没有", "为何没有", "跨文件", "跨模块", "调试", "死锁", "堆栈",
    "debug", "investigat", "root cause", "stack trace", "traceback", "why does",
    "why is", "why did", "race condition", "deadlock",
)
_EXACT_TERMS = (
    "在哪里", "在哪", "哪里", "位置", "哪一行", "哪个文件", "找出", "查找",
    "定义", "配置项", "报错", "异常信息", "where", "locate", "find", "defined",
)
_STOP_WORDS = frozenset(
    "a an and are as at be by can code could def does error explain file files find for "
    "from function functions get have how i in into is it its locate me method module "
    "of on or please return show source tell that the their then this to us use used "
    "using was what when where which why with would you your class call calls callers "
    "callee dependencies dependency impact implementation references reference line "
    "lines configuration config implement implemented works work search read".split()
)
_IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*(?:(?:::|\.)[A-Za-z_$][A-Za-z0-9_$]*)*")
_PATH = re.compile(
    r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9_.*?@\[\]()-]+[/\\])*"
    r"[A-Za-z0-9_.*?@\[\]()-]+\.(?:pyi?|tsx?|jsx?|java|kt|kts|go|rs|cs|c|h|cc|cpp|cxx|hpp|php|rb|vue|json|ya?ml|toml|ini|cfg)"
    r"(?![A-Za-z0-9_])",
    re.I,
)


def _contains(text: str, terms: tuple[str, ...]) -> bool:
    for term in terms:
        if term.isascii():
            # Identifiers such as recall_cache and Callback are anchors, not
            # evidence that the user requested a call-graph traversal.
            endings = {
                "call": r"(?:s|er|ers|ee|ees|ing)?",
                "depend": r"(?:s|ed|ing|ency|encies|ent)?",
                "inherit": r"(?:s|ed|ing|ance)?",
                "reference": r"s?",
                "investigat": r"(?:e|es|ed|ing|ion)",
            }
            if re.search(r"(?<![a-z0-9_])" + re.escape(term) + endings.get(term, "") + r"(?![a-z0-9_])", text):
                return True
        elif term in text:
            return True
    return False


def _unique(values: list[str], limit: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = value.strip()
        if not value or len(value) > 160 or value.casefold() in seen:
            continue
        result.append(value)
        seen.add(value.casefold())
        if len(result) == limit:
            break
    return result


def plan_code_query(query: str, strategy: str = "standard") -> CodeQueryPlan:
    """Extract literal anchors without treating a natural-language sentence as a symbol."""
    text = (query or "")[:6000]
    lowered = text.lower()
    paths = _unique([match.group(0).replace("\\", "/") for match in _PATH.finditer(text)], 4)
    # Quoted snippets include error messages as well as explicit symbol names.
    quoted = re.findall(r"`([^`\n]{1,160})`|\"([^\"\n]{1,160})\"|'([^'\n]{1,160})'|“([^”\n]{1,160})”", text)
    anchors = [next(item for item in group if item).strip() for group in quoted]
    # Call syntax is an explicit code anchor even for short/common names such
    # as f() and get(). Require an adjacent parenthesis to avoid treating
    # ordinary prose followed by a parenthetical aside as a function call.
    call_terms = [match.group(0) for match in _IDENTIFIER.finditer(text) if text[match.end():match.end() + 1] == "("]
    identifiers = [
        match.group(0)
        for match in _IDENTIFIER.finditer(text)
        if match.group(0).lower() not in _STOP_WORDS
        and len(match.group(0)) > 1
        and match.group(0) not in paths
    ]
    terms = _unique(anchors + call_terms + identifiers, 8)
    investigation = _contains(lowered, _INVESTIGATION_TERMS) or bool(
        re.search(r"(?:为什么|为何).{0,18}(?:失败|报错|异常|不生效|没有)", lowered)
    )
    relations = _contains(lowered, _RELATION_TERMS)
    shaped_identifier = any(
        "_" in term or "." in term or "::" in term
        or bool(re.search(r"[a-z][A-Z]|[A-Z]{2}", term))
        for term in identifiers
    )
    exact = bool(paths or anchors or call_terms or shaped_identifier or _contains(lowered, _EXACT_TERMS))
    # A bare identifier is also a useful exact entry point; a semantic question
    # containing one remains semantic unless it asks for location/definition.
    if terms and text.strip().rstrip("?？。") in terms:
        exact = True
    intent = "investigation" if investigation else "relations" if relations else "exact" if exact else "semantic"
    depth = {"fast": 1, "standard": 2, "deep": 3}.get(strategy, 2)
    return CodeQueryPlan(
        intent=intent,
        terms=terms,
        paths=paths,
        use_graph=relations or investigation,
        graph_hops=depth,
        use_agent=strategy != "fast" and (investigation or strategy == "deep"),
    )
