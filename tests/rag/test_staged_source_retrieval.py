"""Pending-source evidence remains usable without a vector or graph build."""

import json
from types import SimpleNamespace

import pytest
from langchain_core.documents import Document

from rag.retrievers.diagnostics import RetrievalDocuments
from rag.retrievers.staged_source_retriever import StagedSourceRetriever


def _document(text="已解析的付款审核说明", *, identifier="preview-1", document_id="pending-doc", kind="text"):
    return Document(page_content=text, metadata={
        "knowledge_base_id": "staged-kb", "document_id": document_id,
        "chunk_id": identifier, "source": "review.md", "revision": "v1",
        "source_state": "parsed", "source_verified": True, "source_origin": "document",
        "_channel": kind, "retrieval_methods": ["source_bm25"],
    })


@pytest.fixture
def source_service(monkeypatch):
    from app.services import staged_source_service

    class Service:
        results = []
        files = []
        versions = []
        windows = {}
        searches = []
        reads = []

        def __init__(self, db, knowledge_base_id, *, allowed_document_ids=None):
            self.db, self.knowledge_base_id = db, knowledge_base_id
            self.scope = allowed_document_ids
            self.diagnostics = []

        def search(self, query, *, limit=12, kind="text"):
            self.searches.append((query, kind, self.scope))
            return self.results[:limit]

        def glob(self, pattern="*", *, limit=20, kind="all"):
            return self.files[:limit]

        def grep(self, pattern, *, path=None, limit=20, kind="all"):
            return [{"path": item["path"], "line": 2, "content": "return 'payment-declined'"} for item in self.files[:limit]]

        def read(self, path, **options):
            self.reads.append((path, options))
            return self.windows[path]

        def source_versions(self):
            return self.versions

        def has_sources(self, *, kind):
            return bool(self.files)

        def document_for_read(self, window, *, method):
            return Document(page_content=window["content"], metadata={
                "knowledge_base_id": self.knowledge_base_id, "document_id": window["document_id"],
                "chunk_id": "explored-window", "source": window["path"], "revision": window["revision"],
                "source_state": "source_ready", "source_verified": window["verified"],
                "retrieval_methods": [method], "_channel": "code",
            })

    monkeypatch.setattr(staged_source_service, "StagedSourceService", Service)
    return Service


def test_pending_document_is_retrieved_even_when_vector_primary_raises(db_engine, source_service):
    source_service.results = [_document()]

    class FailedVectors:
        def retrieve_with_options(self, *args, **kwargs):
            raise RuntimeError("embedding unavailable")

    retrieved = StagedSourceRetriever("staged-kb", primary=FailedVectors()).retrieve_with_options(
        ["付款如何审核？"], query_embedding=[],
    )
    assert len(retrieved) == 1
    assert retrieved[0].metadata["source_state"] == "parsed"
    assert any(item["code"] == "primary_RuntimeError" for item in retrieved.diagnostics)
    assert any(item["code"] == "source_preview_retrieved" and item["count"] == 1 for item in retrieved.diagnostics)


def test_code_factory_available_before_any_active_graph_or_vector(db_engine, source_service):
    from rag.code_graph.retriever import get_code_graph_retriever

    source_service.files = [{"path": "repositories/source-1/payments.py"}]
    source_service.results = [_document("def approve_payment():\n    return True", kind="code")]
    retriever = get_code_graph_retriever("staged-kb")

    assert retriever.is_available() is True
    documents = retriever.get_relevant_documents("approve_payment 定义在哪里？")
    assert documents
    assert not any(item.metadata.get("code_relations") for item in documents)
    assert next(item for item in documents.diagnostics if item["code"] == "no_active_snapshot")["status"] == "skipped"
    source_service.files = []
    assert retriever.is_available() is False


def test_staged_retrieval_respects_document_scope_and_empty_scope(db_engine, source_service):
    source_service.results = [_document(), _document("不应出现的文档", identifier="other", document_id="outside-doc")]
    retriever = StagedSourceRetriever("staged-kb")
    documents = retriever.retrieve_with_options(["付款"], allowed_document_ids={"pending-doc"})

    assert {item.metadata["document_id"] for item in documents} == {"pending-doc"}
    assert source_service.searches[0][2] == {"pending-doc"}
    count = len(source_service.searches)
    assert retriever.retrieve_with_options(["付款"], allowed_document_ids=set()) == []
    assert len(source_service.searches) == count


def _window(path):
    return {"path": path, "content": "return 'payment-declined'", "start_line": 1,
            "end_line": 2, "verified": True, "content_hash": "source-digest",
            "revision": "working-tree-2", "source_complete": True,
            "document_id": "source-preview:source-1"}


def test_semantic_code_fallback_explores_real_source_without_vectors(db_engine, source_service):
    path = "repositories/source-1/payments.py"
    source_service.files = [{"path": path, "display_path": "payments.py"}]
    source_service.windows[path] = _window(path)
    actions = iter([
        {"tool": "grep", "arguments": {"pattern": "payment"}},
        {"tool": "read", "arguments": {"path": path, "start_line": 1, "end_line": 2}},
        {"tool": "finish", "arguments": {}},
    ])
    llm = SimpleNamespace(generate=lambda prompt: json.dumps(next(actions)))
    documents = StagedSourceRetriever("staged-kb", kind="code", llm=llm).get_relevant_documents("付款审核是如何实现的？")

    assert len(documents) == 1
    assert documents[0].page_content == "return 'payment-declined'"
    assert documents[0].metadata["retrieval_methods"] == ["source_read"]
    assert documents[0].metadata["source_verified"] is True
    assert len(source_service.reads) == 2  # tool read plus final live-scope recheck


def test_fast_code_lookup_never_adds_model_planning(db_engine, source_service):
    source_service.files = [{"path": "repositories/source-1/payments.py"}]

    def unexpected_model(prompt):
        raise AssertionError("fast retrieval must not call model")

    result = StagedSourceRetriever("staged-kb", kind="code", llm=SimpleNamespace(generate=unexpected_model)).retrieve_with_options(
        ["付款审核如何实现？"], strategy="fast",
    )
    assert result == []
    assert not any(item["code"].startswith("source_agent") for item in result.diagnostics)


def test_model_cannot_invent_evidence_or_read_undiscovered_path(db_engine, source_service):
    source_service.files = [{"path": "repositories/source-1/payments.py"}]
    actions = iter([
        {"tool": "read", "arguments": {"path": "../../.env"}},
        {"tool": "finish", "arguments": {}},
    ])
    result = StagedSourceRetriever("staged-kb", kind="code", llm=SimpleNamespace(generate=lambda prompt: json.dumps(next(actions)))).get_relevant_documents("付款审核如何实现？")

    assert result == []
    assert source_service.reads == []
    assert any(item["code"] == "source_agent_partial" for item in result.diagnostics)


def test_new_preview_revision_suppresses_old_graph_evidence(db_engine, source_service):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeFile, CodeSnapshot

    with SessionLocal() as db:
        db.add(CodeSnapshot(id="old-snapshot", knowledge_base_id="staged-kb", data_source_id="source-1",
                            revision="old-r1", content_hash="manifest-old", parser_version="v1", status="active"))
        db.add(CodeFile(id="old-file", snapshot_id="old-snapshot", knowledge_base_id="staged-kb",
                        path="payments.py", language="python", content_hash="old-file-hash"))
        db.commit()
    old = _document("旧调用链不应支持新版本", identifier="graph-old", kind="code", document_id="code:old-snapshot")
    old.metadata.update({"snapshot_id": "old-snapshot", "source": "payments.py", "source_content_hash": "old-file-hash",
                         "code_relations": [{"source_name": "old_function", "target_name": "removed_function"}], "source_origin": "repository"})
    new = _document("return 'new-file-version'", identifier="new-preview", kind="code", document_id="source-preview:source-1")
    new.metadata.update({"data_source_id": "source-1", "source_relative_path": "payments.py",
                         "source_content_hash": "new-file-hash", "source_origin": "repository"})
    source_service.results = [new]
    source_service.versions = [{"data_source_id": "source-1", "revision": "new-r2", "files": [{"relative_path": "payments.py", "content_hash": "new-file-hash"}]}]

    class Primary:
        def retrieve_with_options(self, *args, **kwargs):
            return RetrievalDocuments([old])

    documents = StagedSourceRetriever("staged-kb", kind="code", primary=Primary()).get_relevant_documents("payments.py 如何实现？")
    assert len(documents) == 1
    assert "new-file-version" in documents[0].page_content
    assert not documents[0].metadata.get("code_relations")


def test_source_version_replacement_during_planning_discards_old_window(db_engine, source_service, monkeypatch):
    path = "repositories/source-1/payments.py"
    source_service.files = [{"path": path}]
    original = _window(path)
    reads = []

    def replacement(self, path, **options):
        reads.append(path)
        return original if len(reads) == 1 else {**original, "content_hash": "new-revision-hash", "revision": "r3"}

    monkeypatch.setattr(source_service, "read", replacement)
    actions = iter([{"tool": "read", "arguments": {"path": path, "end_line": 2}}, {"tool": "finish", "arguments": {}}])
    result = StagedSourceRetriever("staged-kb", kind="code", llm=SimpleNamespace(generate=lambda prompt: json.dumps(next(actions)))).get_relevant_documents("排查付款失败的原因")

    assert result == []
    assert any(item["code"] == "source_preview_changed" for item in result.diagnostics)


def test_partial_pending_vectors_and_foreign_kb_results_are_not_published(db_engine, source_service):
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument

    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="pending-doc", knowledge_base_id="staged-kb", source_path="review.md",
                                 original_filename="review.md", file_hash="new-file", status="pending"))
        db.commit()
    partial = _document("向量分批写入的未发布片段", identifier="partial-vector")
    foreign = _document("其他知识库的内容", identifier="foreign", document_id="")
    foreign.metadata["knowledge_base_id"] = "other-kb"
    source_service.results = [_document("已经完整解析并发布的文本")]

    class Primary:
        def retrieve_with_options(self, *args, **kwargs):
            return [partial, foreign]

    documents = StagedSourceRetriever("staged-kb", primary=Primary()).get_relevant_documents("审核")
    assert len(documents) == 1
    assert documents[0].page_content == "已经完整解析并发布的文本"


def test_ready_vector_with_previous_document_hash_is_rejected(db_engine, source_service):
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument

    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="pending-doc", knowledge_base_id="staged-kb", source_path="review.md",
                                 original_filename="review.md", file_hash="current-hash", status="ready"))
        db.commit()
    stale = _document("旧版本的向量内容")
    stale.metadata["file_hash"] = "old-hash"

    class Primary:
        def retrieve_with_options(self, *args, **kwargs):
            return [stale]

    assert StagedSourceRetriever("staged-kb", primary=Primary()).get_relevant_documents("审核") == []


def test_final_source_validation_rejects_deleted_seed_evidence(db_engine, source_service, monkeypatch):
    source_service.results = [_document("已撤销来源内容")]
    monkeypatch.setattr(source_service, "validate_document", lambda self, document: False, raising=False)
    assert StagedSourceRetriever("staged-kb").get_relevant_documents("审核") == []


def test_real_pending_document_and_embedded_code_are_searchable_without_chunks_or_vectors(db_engine, tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.staged_source_service import StagedSourceService

    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="pending-doc", knowledge_base_id="staged-kb", source_path="review.md",
                                 original_filename="review.md", file_hash="current-input-hash", status="pending"))
        db.commit()
        prepared = SimpleNamespace(document_id="pending-doc", source_path="review.md", file_hash="current-input-hash", chunk_records=[
            SimpleNamespace(content="付款审核使用审批函数。\n```python\ndef approve_payment():\n    return 'APPROVED'\n```", chunk_index=0, metadata_json={}, page=0, section=None),
        ])
        StagedSourceService(db, "staged-kb", object_store=store).publish_document(prepared)

    text = StagedSourceRetriever("staged-kb").get_relevant_documents("付款审核")
    code = StagedSourceRetriever("staged-kb", kind="code").get_relevant_documents("approve_payment 定义在哪里？")

    assert text and code
    assert text[0].metadata["source_state"] == "parsed"
    assert code[0].metadata["code_snippets"][0]["verified"] is True
    assert "APPROVED" in code[0].page_content
    assert code[0].metadata["document_id"] == "pending-doc"


def test_real_ungraphed_repository_code_searches_before_any_snapshot(db_engine, tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.models.knowledge_base import KnowledgeDataSource
    from app.services.staged_source_service import StagedSourceService
    from rag.code_graph.retriever import get_code_graph_retriever

    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    with SessionLocal() as db:
        db.add(KnowledgeDataSource(id="source-1", knowledge_base_id="staged-kb", name="Uploaded code",
                                   source_type="local_directory", config_json={}, status="preparing"))
        db.commit()
        StagedSourceService(db, "staged-kb", object_store=store).publish_code("source-1", {
            "src/payments.py": b"def approve_payment():\n    return 'APPROVED'\n",
            "web/Review.vue": b"<template>approval form</template>\n",
        }, revision="ungraphed-r1")

    retriever = get_code_graph_retriever("staged-kb")
    assert retriever.is_available()
    documents = retriever.get_relevant_documents("src/payments.py 中 approve_payment 在哪里？")
    assert documents and "APPROVED" in documents[0].page_content
    assert documents[0].metadata["source_state"] == "source_ready"
    assert documents[0].metadata["code_snippets"][0]["revision"] == "ungraphed-r1"
    assert retriever.retrieve_with_options(["approve_payment"], allowed_document_ids={"pending-doc"}) == []


@pytest.mark.parametrize("current_hash,expected", [("old-code-hash", 1), ("new-code-hash", 0)])
def test_ready_document_code_graph_matches_current_block_even_without_preview_hit(db_engine, source_service, current_hash, expected):
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument

    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="pending-doc", knowledge_base_id="staged-kb", source_path="review.md",
                                 original_filename="review.md", file_hash="current-doc-hash", status="ready"))
        db.commit()
    old_code = _document("旧代码图谱命中的函数", kind="code", identifier="graph-doc-code")
    old_code.metadata["source_content_hash"] = "old-code-hash"
    source_service.versions = [{"origin": "document", "document_id": "pending-doc", "revision": "v2",
                                "files": [{"kind": "code", "content_hash": current_hash}]}]

    class Primary:
        def retrieve_with_options(self, *args, **kwargs):
            return [old_code]

    documents = StagedSourceRetriever("staged-kb", kind="code", primary=Primary()).get_relevant_documents("业务实现")
    assert len(documents) == expected
