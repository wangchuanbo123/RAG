"""File retrieval remains usable when embedding/vector dependencies are unavailable."""

from types import SimpleNamespace


def test_runtime_and_route_see_parsed_sources_without_vector_index(db_engine, tmp_path, monkeypatch):
    from sqlalchemy.orm import sessionmaker
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from rag.runtime import runtime
    from app.core.database import SessionLocal
    from app.core.knowledge_bases import DEFAULT_KNOWLEDGE_BASE_ID
    from app.services.staged_source_service import StagedSourceService
    from tests.services.test_staged_source_service import _document
    from tests.conftest import FakeReranker, FakeStreamLLM
    from app.services.rag_service import ask

    store = LocalObjectStore(tmp_path / "objects")
    with SessionLocal() as db:
        _, prepared = _document(db, kb=DEFAULT_KNOWLEDGE_BASE_ID, content="审批需要管理员确认。\n```python\ndef approve_user():\n    return True\n```\n")
        StagedSourceService(db, DEFAULT_KNOWLEDGE_BASE_ID, object_store=store).publish_document(prepared)
    def fail(*args, **kwargs):
        raise ValueError("private-provider-message")
    llm = FakeStreamLLM(answer="管理员确认后启用。[来源1]")
    providers = SimpleNamespace(embedding=SimpleNamespace(get_model=fail), vector_store=SimpleNamespace(open=fail),
        object_store=store, llm=llm, router_llm=llm, rewrite_llm=llm, reranker=FakeReranker(),
        graph_store=lambda *args, **kwargs: SimpleNamespace())
    monkeypatch.setattr(container, "get_provider_container", lambda: providers)
    monkeypatch.setattr(runtime, "get_provider_container", lambda: providers)
    monkeypatch.setattr(runtime, "SessionLocal", sessionmaker(bind=db_engine))
    runtime.get_runtime.cache_clear()
    try:
        rt = runtime.get_runtime()
        assert rt.embedding_model is None
        assert rt.code_retriever.is_available()
        result = ask("审批需要谁确认？", runtime=rt, retrieval_options={"channels": ["text"], "strategy": "fast"})
        assert result["sources"] and result["sources"][0]["source_state"] == "parsed"
        assert "private-provider-message" not in str(result)
    finally:
        runtime.get_runtime.cache_clear()
