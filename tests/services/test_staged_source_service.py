from types import SimpleNamespace
import hashlib

import pytest


def _document(db, *, identity="doc-1", kb="preview-kb", content="审批通过后启用账号。", status="pending", version=1):
    from app.models.knowledge_document import KnowledgeDocument
    digest = hashlib.sha256(content.encode()).hexdigest()
    row = KnowledgeDocument(id=identity, knowledge_base_id=kb, source_path=f"{identity}/manual.md",
                            original_filename="manual.md", file_hash=digest, status=status, current_version_no=version)
    db.add(row)
    db.commit()
    prepared = SimpleNamespace(document_id=identity, source_path=row.source_path, original_filename="manual.md",
        file_hash=digest, file_size=len(content.encode()), chunk_records=[SimpleNamespace(
            content=content, chunk_index=0, page=2, section="审批", metadata_json={})])
    return row, prepared


def _tools(db, tmp_path, **options):
    from app.adapters.local import LocalObjectStore
    from app.services.staged_source_service import StagedSourceService
    return StagedSourceService(db, options.pop("kb", "preview-kb"), object_store=LocalObjectStore(tmp_path / "objects"), **options)


def _repository(db, *, identity="repo-1", kb="preview-kb", status="preparing"):
    from app.models.knowledge_base import KnowledgeDataSource
    row = KnowledgeDataSource(id=identity, knowledge_base_id=kb, source_type="local_directory",
                              name=identity, status=status, config_json={"uploaded_archive": True})
    db.add(row)
    db.commit()
    return row


def test_parsed_pending_document_searches_before_any_vectors_or_chunks(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.models.knowledge_chunk import KnowledgeChunk
    from sqlalchemy import func, select
    with SessionLocal() as db:
        row, prepared = _document(db)
        tools = _tools(db, tmp_path)
        pointer = tools.publish_document(prepared)
        assert pointer["input_hash"] == prepared.file_hash
        assert row.status == "pending"
        assert db.scalar(select(func.count(KnowledgeChunk.id))) == 0
        assert tools.has_sources("text") and not tools.has_sources("code")
        documents = tools.search("审批后账号如何启用？")
        assert documents and "审批通过" in documents[0].page_content
        meta = documents[0].metadata
        assert meta["source_state"] == "parsed" and meta["source_verified"]
        assert meta["source_version_no"] == 1 and meta["page"] == 2
        assert tools.validate_document(documents[0])
        row.status = "ready"
        db.commit()
        assert tools.search("审批") == []
        assert tools.search("审批", include_ready=True)


def test_document_code_block_searches_before_ready_or_code_snapshot(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _, prepared = _document(db, content="示例\n```python\ndef approve_user():\n    return 'enabled'\n```\n")
        tools = _tools(db, tmp_path)
        tools.publish_document(prepared)
        assert tools.has_sources("code")
        documents = tools.search("approve_user 定义在哪里？", kind="code")
        assert documents and "return 'enabled'" in documents[0].page_content
        snippet = documents[0].metadata["code_snippets"][0]
        assert snippet["origin"] == "document" and snippet["verified"]
        assert snippet["line_scope"] == "chunk" and snippet["start_line"] >= 3


def test_archive_source_tools_work_before_graph_and_are_versioned(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _repository(db)
        tools = _tools(db, tmp_path)
        pointer = tools.publish_code("repo-1", {"src/main.py": b"def approve_user():\n    return 1\n"}, revision="r1")
        files = tools.glob("main.py", kind="code")
        assert len(files) == 1 and files[0]["path"] == "repositories/repo-1/src/main.py"
        hits = tools.grep("approve_user", kind="code")
        assert hits[0]["line"] == 1
        window = tools.read(hits[0]["path"])
        assert window["revision"] == "r1" and window["source_state"] == "source_ready"
        documents = tools.search("approve_user", kind="code")
        assert documents[0].metadata["data_source_id"] == "repo-1"
        versions = tools.source_versions()
        assert versions[0]["input_hash"] == pointer["input_hash"]
        assert versions[0]["files"][0]["relative_path"] == "src/main.py"
        tools.publish_code("repo-1", {"src/main.py": b"def approve_user():\n    return 2\n"}, revision="r2")
        assert not tools.validate_document(documents[0])
        assert "return 2" in tools.read(files[0]["path"])["content"]


def test_document_and_kb_scope_never_expose_repository_or_other_documents(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _, prepared = _document(db)
        _, other = _document(db, identity="doc-2", content="第二份私有审批")
        _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_document(prepared)
        tools.publish_document(other)
        tools.publish_code("repo-1", {"secret.py": b"private_approval = True"})
        scoped = _tools(db, tmp_path, allowed_document_ids={"doc-1"})
        assert len(scoped.glob()) == 1
        assert not scoped.has_sources("code")
        assert scoped.grep("private", kind="code") == []
        assert _tools(db, tmp_path, kb="other-kb").glob() == []
        with pytest.raises(FileNotFoundError):
            scoped.read("repositories/repo-1/secret.py")
        assert _tools(db, tmp_path, allowed_document_ids=set()).glob() == []


@pytest.mark.parametrize("status", ["pending_delete", "deleted", "archived"])
def test_deleted_documents_are_not_resurrected_from_cached_objects(db_engine, tmp_path, status):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db)
        tools = _tools(db, tmp_path)
        tools.publish_document(prepared)
        path = tools.glob()[0]["path"]
        docs = tools.search("审批")
        tools.read(path)
        row.status = status
        db.commit()
        assert not tools.has_sources("text") and not tools.validate_document(docs[0])
        assert tools.search("审批") == []
        with pytest.raises(FileNotFoundError):
            tools.read(path)


def test_changed_document_hash_and_version_invalidate_previous_preview(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db)
        tools = _tools(db, tmp_path)
        tools.publish_document(prepared)
        row.current_version_no = 2
        row.file_hash = "new-file-hash"
        db.commit()
        assert not tools.has_sources("text")
        with pytest.raises(ValueError):
            tools.publish_document(prepared)


def test_publisher_rejects_stale_version_and_does_not_create_unregistered_document(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _, prepared = _document(db)
        tools = _tools(db, tmp_path)
        with pytest.raises(ValueError):
            tools.publish_document(prepared, expected_version_no=2)
        prepared.document_id = "unregistered"
        with pytest.raises(ValueError):
            tools.publish_document(prepared)


def test_source_manifest_corruption_and_cross_kb_pointer_are_rejected(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db)
        tools = _tools(db, tmp_path)
        pointer = tools.publish_document(prepared)
        tools.object_store.put_bytes(pointer["manifest_key"], b"broken")
        fresh = _tools(db, tmp_path)
        assert fresh.search("审批") == []
        assert any(item["code"] == "source_preview_integrity_mismatch" for item in fresh.diagnostics)
        row.metadata_json = {"source_preview": {**pointer, "manifest_key": pointer["manifest_key"].replace("/preview-kb/", "/other-kb/")}}
        db.commit()
        assert not tools.has_sources("text")


def test_failed_write_retains_old_pointer_and_idempotent_publish_is_stable(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db)
        tools = _tools(db, tmp_path)
        before = tools.publish_document(prepared)
        assert tools.publish_document(prepared) == before
        monkeypatch.setattr(tools.object_store, "put_bytes", lambda *args: (_ for _ in ()).throw(OSError("storage unavailable")))
        with pytest.raises(OSError):
            tools.publish_document(prepared)
        assert row.metadata_json["source_preview"] == before


@pytest.mark.parametrize("path", ["../secret.py", "/secret.py", "C:/secret.py", "x\\secret.py", "x/../secret.py"])
def test_tools_reject_untrusted_paths(db_engine, tmp_path, path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        tools = _tools(db, tmp_path)
        with pytest.raises(ValueError):
            tools.read(path)
        with pytest.raises(ValueError):
            tools.glob(path)


def test_source_windows_use_actual_lines_and_read_budget(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_code("repo-1", {"long.py": ("\n".join(f"value_{i} = {i}" for i in range(150))).encode()})
        window = tools.read("repositories/repo-1/long.py", start_line=100, max_lines=12)
        assert window["start_line"] == 100 and window["end_line"] == 111
        assert len(window["content"].splitlines()) == 12
        assert window["truncated"] and window["total_lines"] == 150
        assert not tools.read("repositories/repo-1/long.py", start_line=149, max_lines=12)["truncated"]
        assert tools.grep("value_149")[0]["line"] == 150


def test_disabled_data_source_is_not_searchable(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row = _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_code("repo-1", {"main.py": b"source_token = True"})
        row.status = "disabled"
        db.commit()
        assert tools.search("source_token", kind="code") == []
        assert not tools.has_sources("code")


def test_explicit_single_letter_function_anchor_is_searchable(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_code("repo-1", {"short.py": b"def f():\n    return 1\n"})
        assert tools.search("f()在哪里？", kind="code")


def test_document_source_identity_survives_vector_index_hash_activation(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db)
        prepared.source_content_hash = prepared.file_hash
        tools = _tools(db, tmp_path)
        early = tools.publish_document(prepared)
        early_document = tools.search("审批")[0]
        row.file_hash = "legacy-xxh64-identity"
        row.status = "ready"
        db.commit()
        prepared.file_hash = row.file_hash
        activated = tools.publish_document(prepared)
        assert activated["input_hash"] == early["input_hash"]
        assert activated["revision"] == early["revision"]
        assert activated["registered_hash"] == row.file_hash
        assert tools.validate_document(early_document)
        assert tools.read(early_document.metadata["source_path"])["revision"] == early["revision"]


def test_empty_new_repository_manifest_replaces_old_searchable_source(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_code("repo-1", {"main.py": b"old_function = True"})
        assert tools.has_sources("code")
        pointer = tools.publish_code("repo-1", {".env": b"SECRET=hidden", "image.png": b"fake-png"}, revision="r2")
        assert pointer["code_files"] == 0
        assert not tools.has_sources("code")
        assert tools.glob(kind="code") == []
        assert tools.source_versions()[0]["files"] == []


def test_document_version_with_removed_code_still_has_source_version_record(db_engine, tmp_path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        row, prepared = _document(db, content="纯文本文档，没有代码。", status="ready")
        tools = _tools(db, tmp_path)
        tools.publish_document(prepared)
        version = tools.source_versions()[0]
        assert version["document_id"] == row.id and version["origin"] == "document"
        assert not any(item["kind"] == "code" for item in version["files"])


@pytest.mark.parametrize("path", [".env", ".env.production", "credentials.json", "secrets.json", "service-account.json", "node_modules/pkg/main.js", ".git/config", "vendor/lib.py", "image.png"])
def test_code_publisher_enforces_text_and_secret_allowlist(db_engine, tmp_path, path):
    from app.core.database import SessionLocal
    with SessionLocal() as db:
        _repository(db)
        tools = _tools(db, tmp_path)
        tools.publish_code("repo-1", {path: b"TOP_SECRET", "src/main.py": b"allowed_code = True"})
        assert len(tools.glob(kind="code")) == 1
        assert tools.grep("TOP_SECRET", kind="code") == []
