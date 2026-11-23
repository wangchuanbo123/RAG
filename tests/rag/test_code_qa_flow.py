"""Exercise actual code retrieval through answer and streaming provenance."""

from types import SimpleNamespace

from tests.conftest import FakeRetriever, FakeReranker, FakeStreamLLM


def test_code_question_retains_verified_sources_through_complete_qa(db_engine, tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.services.code_index_service import CodeIndexService
    from app.services.rag_service import ask, prepare_context, stream_generate
    from rag.code_graph.retriever import CodeGraphRetriever
    from rag.runtime.runtime import RAGRuntime

    root = tmp_path / "repo"
    root.mkdir()
    (root / "billing.py").write_text("def calculate_total(items):\n    return sum(items)\n", encoding="utf-8")
    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    with SessionLocal() as db:
        built = CodeIndexService(db, "flow-kb", object_store=store, task_queue=object()).index_directory(root, revision="flow-r1")
    llm = FakeStreamLLM(answer="计算项目总额。[来源1]", chunks=["计算总额。", "[来源", "1]"])
    runtime = RAGRuntime(llm=llm, retriever=FakeRetriever(), reranker=FakeReranker(),
                         knowledge_base_id="flow-kb", code_retriever=CodeGraphRetriever("flow-kb"))
    options = {"channels": ["code"], "strategy": "standard", "scope": {}}
    result = ask("calculate_total 定义在哪里？", runtime=runtime, retrieval_options=options)

    assert result["answer"] == "计算项目总额。[来源1]"
    assert result["route"]["channel_results"]["code"]["status"] == "ok"
    assert result["route"]["citation_validation"]["status"] == "valid"
    assert result["code_snippets"][0]["verified"] is True
    assert result["code_snippets"][0]["snapshot_id"] == built["snapshot_id"]
    assert result["sources"][0]["revision"] == "flow-r1"
    assert "已核验归档源码" in llm.calls[-1]

    prepared = prepare_context("calculate_total 定义在哪里？", runtime=runtime, retrieval_options=options)
    streamed = "".join(stream_generate("calculate_total 定义在哪里？", prepared["context"],
                                   runtime=runtime, sources=prepared["sources"], route=prepared["route"]))
    assert streamed == "计算总额。[来源1]"
