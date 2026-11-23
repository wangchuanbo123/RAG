from rag.routing import route_query


def test_explicit_code_paths_and_symbols_reach_code_without_keyword():
    for query in ("process_order 在哪里？", "handleRequest 是怎么工作的？", "src/auth.py 的作用是什么？", "f() 在哪里？", "get() 的定义"):
        route = route_query(query, code_available=True)
        assert "code" in route["selected_channels"]
        assert route["code_plan"]["terms"] or route["code_plan"]["paths"]


def test_domain_relationships_do_not_select_code_without_code_anchor():
    route = route_query("订单模块依赖哪些服务？", code_available=True, graph_available=True)
    assert route["selected_channels"] == ["text", "graph"]
    assert route["code_plan"] == {}


def test_deep_code_plan_is_explainable_and_explicit_text_scope_wins():
    route = route_query("process_order 影响哪些函数？", code_available=True, strategy="deep")
    assert route["code_plan"]["graph_hops"] == 3
    assert route["code_plan"]["use_agent"] is True
    explicit = route_query("process_order 的调用链", explicit_channels=["text"], code_available=True)
    assert explicit["selected_channels"] == ["text"]
    assert explicit["code_plan"] == {}
