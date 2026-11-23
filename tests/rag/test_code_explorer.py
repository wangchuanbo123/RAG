import json

import pytest

from rag.code_graph.explorer import explore_code
from rag.code_graph.query_plan import plan_code_query


class _LLM:
    def __init__(self, *actions):
        self.actions = list(actions)
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return action if isinstance(action, str) else json.dumps(action)


class _Sources:
    revision = "commit-1"
    snapshot_id = "snapshot-1"

    def __init__(self):
        self.calls = []

    def glob(self, pattern, limit):
        self.calls.append(("glob", pattern, limit))
        return [{"path": "src/auth.py", "file_id": "file-1"}]

    def grep(self, pattern, *, path=None, limit=10):
        self.calls.append(("grep", pattern, path, limit))
        return [{"path": "src/auth.py", "line": 42, "content": "approve_user()", "symbol_id": "symbol-1"}]

    def read(self, path, *, start_line, end_line, max_lines):
        self.calls.append(("read", path, start_line, end_line, max_lines))
        return {
            "path": path, "content": "return approve_user()", "start_line": start_line,
            "end_line": start_line, "revision": self.revision, "snapshot_id": self.snapshot_id,
            "content_hash": "sha256-value", "verified": True,
        }


def _plan():
    return plan_code_query("为什么 approve_user 在并发时失败？")


def test_agent_can_search_then_read_verified_source_in_multiple_rounds():
    source = _Sources()
    llm = _LLM(
        {"tool": "grep", "arguments": {"pattern": "approve_user"}},
        {"tool": "read", "arguments": {"path": "src/auth.py", "start_line": 42, "end_line": 46}},
        {"tool": "finish"},
    )
    result = explore_code("排查注册失败", source_service=source, seed_symbols=[], llm=llm, plan=_plan())
    assert len(result.source_windows) == 1
    assert result.source_windows[0]["content"] == "return approve_user()"
    assert result.source_windows[0]["verified"] is True
    assert result.symbol_ids == ["symbol-1"]
    assert "approve_user()" in llm.prompts[1]
    assert result.diagnostics[0]["status"] == "ok"


def test_seed_paths_can_be_read_without_searching_again():
    source = _Sources()
    llm = _LLM({"tool": "read", "arguments": {"path": "src/auth.py"}})
    result = explore_code("排查", source_service=source, seed_symbols=[{"id": "s1", "path": "src/auth.py"}], llm=llm, plan=_plan(), max_steps=1)
    assert len(result.source_windows) == 1
    assert source.calls[0][0] == "read"


@pytest.mark.parametrize("action", [
    {"tool": "shell", "arguments": {"command": "cat .env"}},
    {"tool": "read", "arguments": {"path": ".env"}},
    {"tool": "grep", "arguments": {"pattern": "x", "limit": 100000}},
    {"tool": "grep", "arguments": {"pattern": "x", "limit": True}},
    {"tool": "read", "arguments": {"path": "src/auth.py", "start_line": 100, "end_line": 1}},
    {"tool": "read", "arguments": {"path": "src/auth.py", "max_lines": 101}},
    {"tool": "grep", "arguments": {"pattern": "x", "knowledge_base_id": "other-kb"}},
    {"tool": "finish", "arguments": {"answer": "invented evidence"}},
    {"tool": "read", "arguments": {}, "source_windows": [{"content": "invented"}]},
    "```json\n{\"tool\":\"finish\"}\n```",
    "This is an answer without tool evidence.",
])
def test_invalid_model_actions_cannot_read_or_invent_evidence(action):
    source = _Sources()
    result = explore_code("排查", source_service=source, seed_symbols=[{"id": "s1", "path": "src/auth.py"}], llm=_LLM(action), plan=_plan(), max_steps=1)
    assert result.source_windows == []
    assert source.calls == []
    assert result.diagnostics[0]["status"] == "degraded"


def test_provider_failure_keeps_previously_verified_evidence():
    source = _Sources()
    result = explore_code("排查", source_service=source, seed_symbols=[{"id": "s1", "path": "src/auth.py"}], llm=_LLM(
        {"tool": "read", "arguments": {"path": "src/auth.py"}},
        RuntimeError("sensitive provider error"),
    ), plan=_plan(), max_steps=2)
    assert len(result.source_windows) == 1
    assert result.diagnostics[0]["status"] == "degraded"
    assert "sensitive" not in json.dumps(result.diagnostics)


def test_unverified_or_mismatched_snapshot_read_is_rejected():
    class WrongSnapshot(_Sources):
        def read(self, *args, **kwargs):
            value = super().read(*args, **kwargs)
            value["snapshot_id"] = "other-snapshot"
            return value

    source = WrongSnapshot()
    result = explore_code("排查", source_service=source, seed_symbols=[{"path": "src/auth.py"}], llm=_LLM({"tool": "read", "arguments": {"path": "src/auth.py"}}), plan=_plan(), max_steps=1)
    assert result.source_windows == []


def test_relationships_require_discovered_ids_and_respect_graph_plan():
    calls = []

    def relations(ids, limit):
        calls.append((ids, limit))
        return [{"source": "s1", "target": "s2", "path": "src/auth.py"}]

    result = explore_code("排查", source_service=_Sources(), seed_symbols=[{"id": "s1"}], llm=_LLM({"tool": "relationships", "arguments": {"symbol_ids": ["s1"]}}), plan=_plan(), max_steps=1, relationships=relations)
    assert calls == [(["s1"], 12)]
    assert result.symbol_ids == ["s1", "s2"]
    assert result.source_windows == []

    calls.clear()
    explore_code("排查", source_service=_Sources(), seed_symbols=[{"id": "s1"}], llm=_LLM({"tool": "relationships", "arguments": {"symbol_ids": ["other-kb-symbol"]}}), plan=_plan(), max_steps=1, relationships=relations)
    assert calls == []


def test_no_agent_calls_for_fast_or_ordinary_questions():
    llm = _LLM()
    source = _Sources()
    for plan in (plan_code_query("用户注册如何实现？"), plan_code_query("为什么函数报错？", "fast")):
        result = explore_code("问题", source_service=source, seed_symbols=[], llm=llm, plan=plan)
        assert result.source_windows == []
    assert llm.prompts == []


def test_semantic_deep_plan_cannot_request_graph_tool():
    calls = []
    result = explore_code("语义问题", source_service=_Sources(), seed_symbols=[{"id": "s1"}], llm=_LLM(
        {"tool": "relationships", "arguments": {"symbol_ids": ["s1"]}},
    ), plan=plan_code_query("用户注册如何实现？", "deep"), max_steps=1, relationships=lambda ids, limit: calls.append(ids))
    assert calls == []
    assert result.source_windows == []
    assert result.diagnostics[0]["status"] == "degraded"


def test_tool_rounds_are_capped_and_repeat_actions_do_not_repeat_tool_work():
    llm = _LLM(*[{"tool": "glob", "arguments": {"pattern": "**/*.py"}}] * 10)
    source = _Sources()
    result = explore_code("排查", source_service=source, seed_symbols=[], llm=llm, plan=_plan(), max_steps=100)
    assert len(llm.prompts) == 5
    assert len(source.calls) == 1
    assert result.diagnostics[0]["status"] == "degraded"


def test_grep_hydrates_real_service_hits_for_followup_relationships():
    class RealShapeSources(_Sources):
        def grep(self, pattern, *, path=None, limit=10):
            return [{"file_id": "file-1", "path": "src/auth.py", "line": 42, "content": "approve_user()"}]

        def symbols_for_hits(self, hits):
            assert hits[0]["file_id"] == "file-1"
            return [{"id": "new-symbol", "qualified_name": "auth.approve_user", "path": "src/auth.py", "start_line": 40, "end_line": 50}]

    calls = []
    llm = _LLM(
        {"tool": "grep", "arguments": {"pattern": "approve_user"}},
        {"tool": "relationships", "arguments": {"symbol_ids": ["new-symbol"]}},
    )
    result = explore_code("排查", source_service=RealShapeSources(), seed_symbols=[], llm=llm, plan=_plan(), max_steps=2,
                          relationships=lambda ids, limit: calls.append(ids) or [])
    assert calls == [["new-symbol"]]
    assert result.symbol_ids == ["new-symbol"]
    assert "auth.approve_user" in llm.prompts[1]
    assert "new-symbol" in llm.prompts[1]
