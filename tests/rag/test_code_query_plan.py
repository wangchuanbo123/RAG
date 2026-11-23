import pytest

from rag.code_graph.query_plan import plan_code_query


@pytest.mark.parametrize("query,term", [
    ("approve_user 函数在哪里定义？", "approve_user"),
    ("Where is UserService defined?", "UserService"),
    ("定位 `x` 的定义", "x"),
    ("查找报错 “request timed out”", "request timed out"),
    ("where is recall_cache?", "recall_cache"),
])
def test_exact_questions_keep_searchable_anchors(query, term):
    plan = plan_code_query(query)
    assert plan.intent == "exact"
    assert term in plan.terms
    assert not plan.use_graph
    assert not plan.use_agent


def test_ordinary_chinese_semantics_are_not_misused_as_symbol_search():
    plan = plan_code_query("用户注册审核是怎么实现的？")
    assert plan.intent == "semantic"
    assert plan.terms == []
    assert not plan.use_agent


def test_paths_and_globs_are_extracted_separately():
    plan = plan_code_query("src/auth/users.py 和 web\\src\\*.ts 中在哪里处理登录？")
    assert plan.intent == "exact"
    assert plan.paths == ["src/auth/users.py", "web/src/*.ts"]


def test_dynamic_frontend_route_paths_are_preserved_literally():
    plan = plan_code_query("pages/[id].tsx 和 app/(auth)/[[...slug]]/page.tsx 在哪？")
    assert plan.paths == ["pages/[id].tsx", "app/(auth)/[[...slug]]/page.tsx"]
    assert plan.intent == "exact"


@pytest.mark.parametrize("query", [
    "谁调用了 approve_user，修改后影响哪些模块？",
    "What are the dependencies of UserService?",
    "Show references to approveUser",
    "Find incoming calls to Service.run",
])
def test_relation_questions_get_bounded_graph_expansion(query):
    plan = plan_code_query(query)
    assert plan.intent == "relations"
    assert plan.use_graph
    assert plan.graph_hops == 2
    assert not plan.use_agent


def test_complex_failures_use_agent_but_fast_mode_remains_bounded():
    query = "为什么 approve_user 在并发请求时失败？请跨模块排查根因。"
    plan = plan_code_query(query)
    assert plan.intent == "investigation"
    assert plan.use_agent and plan.use_graph
    assert plan_code_query(query, "fast").use_agent is False
    assert plan_code_query(query, "fast").graph_hops == 1
    assert plan_code_query(query, "deep").graph_hops == 3


def test_deep_mode_explores_even_for_semantic_question():
    plan = plan_code_query("用户注册审核如何实现？", "deep")
    assert plan.intent == "semantic"
    assert plan.use_agent
    assert not plan.use_graph


def test_planning_input_and_anchor_count_are_bounded():
    plan = plan_code_query("定位 " + " ".join(f"`symbol_{i}`" for i in range(50)))
    assert len(plan.terms) == 8


def test_plain_identifier_is_exact():
    assert plan_code_query("approve_user").intent == "exact"


@pytest.mark.parametrize("query", ["解释 approve_user 的实现", "Explain UserService behavior", "approveUser 如何处理参数？"])
def test_explicit_code_identifiers_take_the_direct_entry_point(query):
    assert plan_code_query(query).intent == "exact"


@pytest.mark.parametrize("query,term", [("f()在哪里", "f"), ("get()定义", "get")])
def test_call_syntax_preserves_short_and_common_function_names(query, term):
    plan = plan_code_query(query)
    assert plan.intent == "exact"
    assert term in plan.terms


def test_parenthetical_prose_does_not_create_a_call_anchor():
    assert "get" not in plan_code_query("get (an explanation) of registration").terms
