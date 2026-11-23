"""Behavioral coverage for scoped, versioned mixed code question answering."""

from types import SimpleNamespace


def _build(tmp_path, monkeypatch, files, *, revision="r1"):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.core.knowledge_bases import DEFAULT_KNOWLEDGE_BASE_ID
    from app.services.code_index_service import CodeIndexService
    from rag.code_graph.retriever import CodeGraphRetriever

    root = tmp_path / "source"
    root.mkdir(exist_ok=True)
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    with SessionLocal() as db:
        result = CodeIndexService(db, DEFAULT_KNOWLEDGE_BASE_ID, object_store=store, task_queue=object()).index_directory(root, revision=revision)
    return CodeGraphRetriever(DEFAULT_KNOWLEDGE_BASE_ID), root, store, result


def _vectors(monkeypatch, result=()):
    from app.services.code_vector_service import CodeVectorService

    calls = []

    def search(self, query, limit, **options):
        calls.append((query, options))
        return list(result)

    monkeypatch.setattr(CodeVectorService, "hybrid_search", search)
    return calls


def test_exact_symbol_reads_past_parser_excerpt_without_vector_search(db_engine, tmp_path, monkeypatch):
    body = "def calculate_total():\n" + "".join(f"    part_{n} = {n}\n" for n in range(45)) + "    return 'complete-implementation'\n"
    retriever, _, _, snapshot = _build(tmp_path, monkeypatch, {"billing.py": body})
    calls = _vectors(monkeypatch)

    documents = retriever.get_relevant_documents("calculate_total 定义在哪里？")

    assert calls == []
    target = next(item for item in documents if item.metadata["qualified_name"].endswith("calculate_total"))
    assert "complete-implementation" in target.page_content
    assert target.metadata["source_verified"] is True
    assert target.metadata["snapshot_id"] == snapshot["snapshot_id"]
    assert target.metadata["end_line"] == 47
    assert target.metadata["code_snippets"][0]["content_hash"]
    assert not any(item["status"] == "degraded" for item in documents.diagnostics)


def test_semantic_question_keeps_vector_recall_and_verifies_source(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.repositories.code_graph_repository import CodeGraphRepository

    retriever, _, _, _ = _build(tmp_path, monkeypatch, {"stock.py": "def release_inventory():\n    return 'stock-release'\n"})
    with SessionLocal() as db:
        symbol = CodeGraphRepository(db, retriever.knowledge_base_id).search_symbols("release_inventory", 1)[0]
    calls = _vectors(monkeypatch, [{**symbol, "retrieval_methods": ["vector"]}])

    documents = retriever.get_relevant_documents("库存释放的业务流程如何工作？")

    assert len(calls) == 1
    assert documents[0].metadata["retrieval_methods"] == ["vector"]
    assert documents[0].metadata["source_verified"] is True
    assert "stock-release" in documents[0].page_content


def test_english_semantic_question_skips_source_scan_before_vector_recall(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.repositories.code_graph_repository import CodeGraphRepository
    from app.services.code_source_service import CodeSourceService

    retriever, _, _, _ = _build(tmp_path, monkeypatch, {
        "accounts.py": "def accept_account():\n    return 'account-is-approved'\n",
    })
    with SessionLocal() as db:
        symbol = CodeGraphRepository(db, retriever.knowledge_base_id).search_symbols("accept_account", 1)[0]
    calls = _vectors(monkeypatch, [{**symbol, "retrieval_methods": ["vector"]}])

    def unexpected_scan(self, *args, **kwargs):
        raise AssertionError("semantic prose must not scan source objects before vector recall")

    monkeypatch.setattr(CodeSourceService, "grep", unexpected_scan)
    documents = retriever.get_relevant_documents("How does the registration approval workflow work?")

    assert len(calls) == 1
    assert len(documents) == 1
    assert documents[0].metadata["source_verified"] is True
    assert "account-is-approved" in documents[0].page_content


def test_literal_error_search_finds_source_beyond_symbol_first_page(db_engine, tmp_path, monkeypatch):
    body = "def validate_payment():\n" + "".join(f"    step_{n} = {n}\n" for n in range(130)) + "    raise ValueError('PAYMENT_GATEWAY_DENIED')\n"
    retriever, _, _, _ = _build(tmp_path, monkeypatch, {
        "payments.py": body,
        "error_names.py": "def PAYMENT_GATEWAY_DENIED():\n    return 'a-symbol-with-the-same-name'\n",
    })
    calls = _vectors(monkeypatch)

    documents = retriever.get_relevant_documents('报错 "PAYMENT_GATEWAY_DENIED" 在哪里？')

    assert not calls
    hit = next(item for item in documents
               if item.metadata["source"] == "payments.py" and item.metadata["start_line"] > 100)
    assert hit.metadata["source_verified"] is True
    assert hit.metadata["start_line"] > 100
    assert hit.metadata["end_line"] == 132


def test_path_and_literal_search_does_not_stop_at_file_symbol(db_engine, tmp_path, monkeypatch):
    body = "def validate_payment():\n" + "".join(f"    step_{n} = {n}\n" for n in range(130)) + "    raise ValueError('付款被上游拒绝')\n"
    retriever, _, _, _ = _build(tmp_path, monkeypatch, {"payments.py": body})
    _vectors(monkeypatch)

    documents = retriever.get_relevant_documents('payments.py 中 "付款被上游拒绝" 在哪一行？')

    assert any(item.metadata["start_line"] > 100 and "付款被上游拒绝" in item.page_content for item in documents)


def test_bare_filename_finds_nested_file_and_literal(db_engine, tmp_path, monkeypatch):
    retriever, _, _, _ = _build(tmp_path, monkeypatch, {
        "src/handler.py": "def submit():\n    raise ValueError('拒绝提交')\n",
    })
    calls = _vectors(monkeypatch)

    documents = retriever.get_relevant_documents('handler.py 中 "拒绝提交" 在哪里？')

    assert documents
    assert not calls
    assert all(item.metadata["source"] == "src/handler.py" for item in documents)
    assert any("拒绝提交" in item.page_content for item in documents)
    assert documents[0].metadata["code_snippets"][0]["snapshot_id"]


def test_relationship_question_traverses_multiple_hops_but_plain_lookup_does_not(db_engine, tmp_path, monkeypatch):
    retriever, _, _, _ = _build(tmp_path, monkeypatch, {
        "flow.py": "def start_job():\n    return process_job()\n\ndef process_job():\n    return finish_job()\n\ndef finish_job():\n    return 'finished'\n",
    })
    _vectors(monkeypatch)

    documents = retriever.get_relevant_documents("start_job 的调用链是什么？")
    assert {item.metadata["qualified_name"].rsplit(".", 1)[-1] for item in documents} >= {"start_job", "process_job", "finish_job"}
    graph_diagnostic = next(item for item in documents.diagnostics if item["code"] == "code_graph_expansion")
    assert graph_diagnostic["detail"]["hops"] == 2
    assert graph_diagnostic["count"] == 2

    plain = retriever.get_relevant_documents("start_job 定义在哪里？")
    assert len(plain) == 1
    assert not plain[0].metadata["code_relations"]


def test_missing_or_corrupt_object_uses_honest_excerpt_line_range(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeFile
    from sqlalchemy import select

    body = "def lengthy_task():\n" + "".join(f"    step_{n} = {n}\n" for n in range(55)) + "    return 'not-in-excerpt'\n"
    retriever, _, store, _ = _build(tmp_path, monkeypatch, {"task.py": body})
    _vectors(monkeypatch)
    with SessionLocal() as db:
        code_file = db.scalar(select(CodeFile))
        with store.materialize(code_file.object_key) as path:
            path.write_text("tampered source", encoding="utf-8")

    documents = retriever.get_relevant_documents("lengthy_task 在哪里？")

    assert len(documents) == 1
    assert documents[0].metadata["source_verified"] is False
    assert documents[0].metadata["end_line"] == 30
    assert documents[0].metadata["source_truncated"] is True
    assert "未核验" in documents[0].page_content
    assert "not-in-excerpt" not in documents[0].page_content
    assert any(item["code"] == "source_integrity_mismatch" for item in documents.diagnostics)


def test_graph_without_new_neighbors_preserves_remaining_semantic_seeds(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.repositories.code_graph_repository import CodeGraphRepository

    content = "\n".join(f"def step_{number}():\n    return {number}\n" for number in range(6))
    retriever, _, _, _ = _build(tmp_path, monkeypatch, {"unrelated.py": content})
    with SessionLocal() as db:
        symbols = [item for item in CodeGraphRepository(db, retriever.knowledge_base_id).list_symbols() if item["kind"] == "FUNCTION"]
    _vectors(monkeypatch, symbols)

    documents = retriever._retrieve("代码依赖关系", 6)

    assert len(documents) == 6
    assert {item.metadata["qualified_name"] for item in documents} == {item["qualified_name"] for item in symbols}


def test_graph_expansion_respects_document_scope_and_ready_state(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeSymbol
    from app.models.knowledge_document import KnowledgeDocument
    from sqlalchemy import select

    retriever, _, _, _ = _build(tmp_path, monkeypatch, {
        "visible.py": "def visible_task():\n    return hidden_task()\n",
        "hidden.py": "def hidden_task():\n    return 'excluded-source-secret'\n",
    })
    _vectors(monkeypatch)
    with SessionLocal() as db:
        for document_id in ("visible-document", "hidden-document"):
            db.add(KnowledgeDocument(
                id=document_id, knowledge_base_id=retriever.knowledge_base_id,
                source_path=f"{document_id}.md", original_filename=f"{document_id}.md",
                file_hash=document_id, file_size=20, status="ready",
            ))
        for symbol in db.scalars(select(CodeSymbol)):
            document_id = "hidden-document" if symbol.qualified_name.startswith("hidden") else "visible-document"
            symbol.metadata_json = {"document_source": {"document_id": document_id}}
        db.commit()

    documents = retriever.retrieve_with_options(["visible_task 调用链"], allowed_document_ids={"visible-document"})

    assert documents
    assert all(item.metadata["document_id"] == "visible-document" for item in documents)
    assert all(not item.metadata["code_relations"] for item in documents)
    assert all("excluded-source-secret" not in item.page_content for item in documents)
    with SessionLocal() as db:
        db.get(KnowledgeDocument, "visible-document").status = "deleted"
        db.commit()
    assert retriever.retrieve_with_options(["visible_task 调用链"], allowed_document_ids={"visible-document"}) == []


def test_document_invalidated_during_source_read_never_falls_back_to_cached_excerpt(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeSymbol
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.code_source_service import CodeSourceService
    from sqlalchemy import select

    retriever, _, _, _ = _build(tmp_path, monkeypatch, {"doc_code.py": "def visible_task():\n    return 'must-disappear'\n"})
    _vectors(monkeypatch)
    with SessionLocal() as db:
        db.add(KnowledgeDocument(
            id="source-document", knowledge_base_id=retriever.knowledge_base_id,
            source_path="guide.md", original_filename="guide.md", file_hash="doc-hash",
            file_size=20, status="ready",
        ))
        for symbol in db.scalars(select(CodeSymbol)):
            symbol.metadata_json = {"document_source": {"document_id": "source-document"}}
        db.commit()

    def invalidate(self, symbol, **options):
        self.db.get(KnowledgeDocument, "source-document").status = "deleted"
        self.db.commit()
        raise FileNotFoundError("document is no longer ready")

    monkeypatch.setattr(CodeSourceService, "read_symbol", invalidate)
    documents = retriever.retrieve_with_options(["visible_task 定义在哪里"], allowed_document_ids={"source-document"})

    assert documents == []
    assert not any(item["code"] == "source_excerpt_fallback" for item in documents.diagnostics)


def test_activation_during_vector_search_keeps_answer_on_original_snapshot(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.repositories.code_graph_repository import CodeGraphRepository
    from app.services.code_index_service import CodeIndexService
    from app.services.code_vector_service import CodeVectorService

    retriever, root, store, first = _build(tmp_path, monkeypatch, {"service.py": "def target():\n    return 'original-version'\n"})

    def switching_search(self, query, limit, **options):
        (root / "service.py").write_text("def target():\n    return 'new-version-secret'\n", encoding="utf-8")
        CodeIndexService(self.db, retriever.knowledge_base_id, object_store=store, task_queue=object()).index_directory(root, revision="r2")
        return CodeGraphRepository(self.db, retriever.knowledge_base_id).search_symbols("target", 1)

    monkeypatch.setattr(CodeVectorService, "hybrid_search", switching_search)
    documents = retriever.get_relevant_documents("解释 target 函数如何工作")

    assert documents
    assert {item.metadata["snapshot_id"] for item in documents} == {first["snapshot_id"]}
    assert "original-version" in documents[0].page_content
    assert "new-version-secret" not in documents[0].page_content
    assert any(item["code"] == "code_snapshot_changed" for item in documents.diagnostics)


def test_complex_question_adds_only_verified_agent_source_windows(db_engine, tmp_path, monkeypatch):
    import json

    retriever, _, _, _ = _build(tmp_path, monkeypatch, {"handler.py": "def handle_request():\n    raise ValueError('downstream-offline')\n"})
    _vectors(monkeypatch)
    actions = iter([
        {"tool": "read", "arguments": {"path": "handler.py", "start_line": 1, "end_line": 2}},
        {"tool": "finish", "arguments": {}},
    ])
    retriever.llm = SimpleNamespace(generate=lambda prompt: json.dumps(next(actions)))

    documents = retriever.get_relevant_documents("排查 handle_request 为什么失败")

    assert any(item.metadata["retrieval_methods"] == ["source_read"] for item in documents)
    assert all(item.metadata["source_verified"] for item in documents)
    assert any(item["code"] == "code_agent_explored" and item["count"] == 1 for item in documents.diagnostics)
