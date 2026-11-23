"""Independent regression checks for source discovery and authorization edges."""

from types import SimpleNamespace

from sqlalchemy import select, update


def _retriever(tmp_path, monkeypatch, files):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.services.code_index_service import CodeIndexService
    from app.services.code_vector_service import CodeVectorService
    from rag.code_graph.retriever import CodeGraphRetriever

    root = tmp_path / "boundary-source"
    root.mkdir()
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode())
    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    monkeypatch.setattr(CodeVectorService, "hybrid_search", lambda *args, **kwargs: [])
    with SessionLocal() as db:
        CodeIndexService(db, "boundary-kb", object_store=store, task_queue=object()).index_directory(root, revision="boundary-r1")
    return CodeGraphRetriever("boundary-kb")


def test_explicit_error_in_named_file_is_searched_beyond_first_source_page(db_engine, tmp_path, monkeypatch):
    source = "def handler():\n" + "".join(f"    value_{number} = {number}\n" for number in range(135)) + "    raise ValueError('BOUNDARY_TOKEN_MISSING')\n"
    retriever = _retriever(tmp_path, monkeypatch, {"handler.py": source})
    documents = retriever.get_relevant_documents("where is 'BOUNDARY_TOKEN_MISSING' in handler.py?")
    assert any("raise ValueError('BOUNDARY_TOKEN_MISSING')" in item.page_content for item in documents)


def test_bare_filename_can_discover_nested_repository_file(db_engine, tmp_path, monkeypatch):
    retriever = _retriever(tmp_path, monkeypatch, {"src/target.py": "def target():\n    return 'nested-evidence'\n"})
    documents = retriever.get_relevant_documents("where is target.py?")
    assert any("nested-evidence" in item.page_content for item in documents)


def test_revoked_document_does_not_reappear_through_excerpt_fallback(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeSymbol
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.code_source_service import CodeSourceService

    retriever = _retriever(tmp_path, monkeypatch, {"secret.py": "def scoped_secret():\n    return 'revoked-secret-evidence'\n"})
    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="revoked-doc", knowledge_base_id="boundary-kb", source_path="secret.md",
                                 original_filename="secret.md", file_hash="doc-hash", status="ready"))
        for symbol in db.scalars(select(CodeSymbol)):
            symbol.metadata_json = {"document_source": {"document_id": "revoked-doc", "chunk_index": 0}}
        db.commit()
    original = CodeSourceService.read_symbol

    def revoke_before_read(self, symbol, **kwargs):
        self.db.execute(update(KnowledgeDocument).where(KnowledgeDocument.id == "revoked-doc").values(status="deleted"))
        self.db.commit()
        return original(self, symbol, **kwargs)

    monkeypatch.setattr(CodeSourceService, "read_symbol", revoke_before_read)
    documents = retriever.get_relevant_documents("where is scoped_secret defined?")
    assert not any("revoked-secret-evidence" in item.page_content for item in documents)
