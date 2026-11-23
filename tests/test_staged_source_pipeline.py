"""Sources become searchable before model-dependent indexing finishes."""

import hashlib
from types import SimpleNamespace
import zipfile

import pytest
from langchain_core.documents import Document
from sqlalchemy import func, select


def _infrastructure(tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container

    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(
        object_store=store, task_queue=SimpleNamespace(enqueue=lambda _: None),
    ))
    monkeypatch.setattr("rag.indexing.index_manager.IMAGE_EXTRACTION_ENABLED", False)
    monkeypatch.setattr("rag.indexing.index_manager.load_document", lambda path, **kwargs: [
        Document(page_content=path.read_text(encoding="utf-8"), metadata={})
    ])
    return store


def _document(db, path, *, document_id="document-1", version=1):
    from app.models.knowledge_document import KnowledgeDocument

    document = KnowledgeDocument(id=document_id, knowledge_base_id="preview-kb", source_path=path.name,
        original_filename=path.name, file_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
        file_size=path.stat().st_size, status="pending", current_version_no=version)
    db.add(document)
    db.commit()
    return document


def test_document_is_searchable_while_vectors_are_blocked_and_after_failure(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.knowledge_chunk import KnowledgeChunk
    from app.services.staged_source_service import StagedSourceService
    from rag.indexing.index_manager import IndexManager
    from rag.utils.file_hash import file_hash

    store = _infrastructure(tmp_path, monkeypatch)
    source = tmp_path / "guide.txt"
    source.write_text("订单退款审批由财务负责人完成。\n```python\ndef approve_refund():\n    return 'APPROVED'\n```\n", encoding="utf-8")
    with SessionLocal() as db:
        document = _document(db, source)
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=object())

        def blocked_vectors(*args, **kwargs):
            with SessionLocal() as reader_db:
                service = StagedSourceService(reader_db, "preview-kb", object_store=store)
                text = service.search("退款审批", kind="text")
                code = service.search("approve_refund", kind="code")
                assert text and code
                assert text[0].metadata["source_state"] == "parsed"
                assert code[0].metadata["code_snippets"][0]["verified"] is True
                assert reader_db.scalar(select(func.count(KnowledgeChunk.id))) == 0
            raise RuntimeError("embedding provider unavailable")

        monkeypatch.setattr(manager, "_write_prepared_vectors", blocked_vectors)
        with pytest.raises(RuntimeError, match="embedding provider unavailable"):
            manager.index_document(source.name, source, file_hash(source), "pending-vectors", document.id)
        db.refresh(document)
        assert document.status == "failed"
        assert document.chunk_count == 0
        assert StagedSourceService(db, "preview-kb", object_store=store).search("退款审批", kind="text")
        assert not StagedSourceService(db, "other-kb", object_store=store).search("退款审批", kind="text")


def test_new_version_during_parse_cannot_publish_old_revision(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from rag.indexing.index_manager import IndexManager

    _infrastructure(tmp_path, monkeypatch)
    source = tmp_path / "manual.txt"
    source.write_text("The same content can still belong to a newer document version.", encoding="utf-8")
    with SessionLocal() as db:
        document = _document(db, source)
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=object())

        def superseding_parse(path, **kwargs):
            document.current_version_no = 2
            db.commit()
            return [Document(page_content=path.read_text(), metadata={})]

        monkeypatch.setattr("rag.indexing.index_manager.load_document", superseding_parse)
        monkeypatch.setattr(manager, "_write_prepared_vectors", lambda *a, **kw: pytest.fail("stale parse must not reach vectors"))
        with pytest.raises(ValueError, match="version changed"):
            manager.index_document(source.name, source, document.file_hash, "active", document.id)
        assert not (document.metadata_json or {}).get("source_preview")


def test_unregistered_shadow_parse_does_not_publish_a_random_document_id(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument
    from rag.indexing.index_manager import IndexManager, PreparedDocument

    _infrastructure(tmp_path, monkeypatch)
    with SessionLocal() as db:
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=object())
        manager._publish_prepared_source(PreparedDocument(document_id="temporary-shadow-id", source_path="not-registered.txt",
            original_filename="not-registered.txt", file_hash="hash", file_size=10,
            vector_documents=[], chunk_records=[]))
        assert db.scalar(select(func.count(KnowledgeDocument.id))) == 0


def test_registered_document_rebuild_publishes_text_before_shadow_vectors(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services.staged_source_service import StagedSourceService
    from rag.indexing.index_manager import IndexManager
    from tests.test_index import FakeVectorProvider

    store = _infrastructure(tmp_path, monkeypatch)
    root = tmp_path / "rebuild"
    root.mkdir()
    source = root / "knowledge-bases" / "preview-kb" / "manual.txt"
    source.parent.mkdir(parents=True)
    source.write_text("REBUILD_EARLY_SOURCE needs no embedding provider to become readable.", encoding="utf-8")
    with SessionLocal() as db:
        document = _document(db, source)
        document.source_path = "knowledge-bases/preview-kb/manual.txt"
        db.commit()
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=FakeVectorProvider())

        def unavailable_vectors(*args, **kwargs):
            assert StagedSourceService(db, "preview-kb", object_store=store).search("REBUILD_EARLY_SOURCE", kind="text")
            raise RuntimeError("shadow vector unavailable")

        monkeypatch.setattr(manager, "_write_prepared_vectors", unavailable_vectors)
        outcome = manager.rebuild(root, job_id="preview-rebuild")
        assert outcome["status"] == "failed"
        assert document.status == "pending"
        assert document.metadata_json["source_preview"]["status"] == "ready"


def test_document_code_preview_survives_ready_hash_transition(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services.staged_source_service import StagedSourceService
    from rag.indexing.index_manager import IndexManager
    from rag.utils.file_hash import file_hash
    from tests.test_index import FakeVectorProvider

    store = _infrastructure(tmp_path, monkeypatch)
    source = tmp_path / "code-guide.txt"
    source.write_text("```python\ndef initialize_workspace():\n    return 'READY_WITHOUT_CODE_GRAPH'\n```\n", encoding="utf-8")
    with SessionLocal() as db:
        document = _document(db, source)
        registered_hash = document.file_hash
        provider = FakeVectorProvider()
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=provider)
        before_activation = []
        write_vectors = manager._write_prepared_vectors

        def inspect_then_write(*args, **kwargs):
            service = StagedSourceService(db, "preview-kb", object_store=store)
            path = service.glob("*", kind="code")[0]["path"]
            before_activation.append(service.read(path))
            return write_vectors(*args, **kwargs)

        monkeypatch.setattr(manager, "_write_prepared_vectors", inspect_then_write)
        count = manager.index_document(source.name, source, file_hash(source), "active", document.id)
        db.refresh(document)
        assert count > 0 and document.status == "ready"
        assert document.file_hash != registered_hash
        assert document.metadata_json["source_preview"]["input_hash"] == registered_hash
        assert document.metadata_json["source_preview"]["registered_hash"] == document.file_hash
        assert StagedSourceService(db, "preview-kb", object_store=store).search("initialize_workspace", kind="code")
        old_card = before_activation[0]
        current = StagedSourceService(db, "preview-kb", object_store=store).read(old_card["path"])
        assert current["input_hash"] == old_card["input_hash"]
        assert current["revision"] == old_card["revision"]
        assert current["content_hash"] == old_card["content_hash"]


def test_post_activation_preview_failure_never_removes_valid_vectors(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services.staged_source_service import StagedSourceService
    from rag.indexing.index_manager import IndexManager
    from rag.utils.file_hash import file_hash
    from tests.test_index import FakeVectorProvider

    _infrastructure(tmp_path, monkeypatch)
    source = tmp_path / "refresh-failure.txt"
    source.write_text("Successful vector activation must survive a preview refresh outage.", encoding="utf-8")
    publish = StagedSourceService.publish_document
    attempts = []

    def publish_then_fail(self, *args, **kwargs):
        attempts.append(True)
        if len(attempts) == 2:
            raise OSError("preview object store unavailable")
        return publish(self, *args, **kwargs)

    monkeypatch.setattr(StagedSourceService, "publish_document", publish_then_fail)
    with SessionLocal() as db:
        document = _document(db, source)
        provider = FakeVectorProvider()
        manager = IndexManager(db, knowledge_base_id="preview-kb", embedding=object(), vector_provider=provider)
        count = manager.index_document(source.name, source, file_hash(source), "active", document.id)
        db.refresh(document)
        assert count > 0 and document.status == "ready"
        assert document.metadata_json["source_preview_error"] == "SOURCE_PREVIEW_REFRESH_FAILED"
        assert len(provider.client.get_collection("active").records) == count
        assert len(manager.repo.list_chunks_for_document(document.id)) == count


def _code_source(db):
    from app.models.knowledge_base import KnowledgeDataSource

    source = KnowledgeDataSource(id="code-source", knowledge_base_id="preview-kb", name="Code source",
        source_type="local_directory", status="active", config_json={"index_code": True})
    db.add(source)
    db.commit()
    return source


def test_code_source_and_configs_are_searchable_before_ast_failure(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services.code_index_service import CodeIndexService
    from app.services.staged_source_service import StagedSourceService

    store = _infrastructure(tmp_path, monkeypatch)
    root = tmp_path / "repository"
    root.mkdir()
    (root / "main.py").write_text("def process_order():\n    return 'PAYMENT_DONE'\n")
    (root / "Login.vue").write_text("<template>LOGIN_CONFIRM_ACTION</template>")
    (root / "settings.yaml").write_text("order_queue: ORDER_RETRY_QUEUE\n")
    (root / ".env.json").write_text('{"private":"ENV_CONTENT_MUST_NOT_SEARCH"}')
    (root / "credentials.json").write_text('{"private":"CREDENTIAL_CONTENT_MUST_NOT_SEARCH"}')
    (root / "binary.py").write_bytes(b"\x00BINARY_CONTENT_MUST_NOT_SEARCH")
    with SessionLocal() as db:
        source = _code_source(db)
        service = CodeIndexService(db, "preview-kb", object_store=store, task_queue=object())

        def broken_parser(files):
            preview = StagedSourceService(db, "preview-kb", object_store=store)
            assert preview.search("PAYMENT_DONE", kind="code")
            assert preview.search("LOGIN_CONFIRM_ACTION", kind="code")
            assert preview.search("ORDER_RETRY_QUEUE", kind="code")
            raise RuntimeError("AST parser unavailable")

        monkeypatch.setattr(service, "_parse_parallel", broken_parser)
        with pytest.raises(RuntimeError, match="AST parser unavailable"):
            service.index_directory(root, data_source_id=source.id, revision="source-r1")
        preview = StagedSourceService(db, "preview-kb", object_store=store)
        assert preview.search("LOGIN_CONFIRM_ACTION", kind="code")
        assert not preview.search("ENV_CONTENT_MUST_NOT_SEARCH", kind="code")
        assert not preview.search("CREDENTIAL_CONTENT_MUST_NOT_SEARCH", kind="code")
        assert not preview.search("BINARY_CONTENT_MUST_NOT_SEARCH", kind="code")


def test_safe_zip_is_searchable_immediately_after_unpacking(db_engine, tmp_path, monkeypatch):
    from app.core import config
    from app.core.database import SessionLocal
    from app.services.code_archive_service import CodeArchiveService
    from app.services.staged_source_service import StagedSourceService

    store = _infrastructure(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "DOC_DIR", tmp_path / "archive-documents")
    archive = tmp_path / "source.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("repo/service.py", "def handler():\n    return 'UNPACKED_AND_SEARCHABLE'\n")
        package.writestr("repo/view.vue", "<template>UPLOAD_UI_ACTION</template>")
    with SessionLocal() as db:
        archives = CodeArchiveService(db, "preview-kb", SimpleNamespace(enqueue=lambda _: None))
        source = archives.stage("code.zip", archive, "test-user")
        archives.prepare(source)
        preview = StagedSourceService(db, "preview-kb", object_store=store)
        assert preview.search("UNPACKED_AND_SEARCHABLE", kind="code")
        assert preview.search("UPLOAD_UI_ACTION", kind="code")
        assert source.config_json["source_preview"]["status"] == "ready"


def test_unsafe_zip_never_publishes_searchable_source(db_engine, tmp_path, monkeypatch):
    from app.core import config
    from app.core.database import SessionLocal
    from app.services.code_archive_service import CodeArchiveService

    _infrastructure(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "DOC_DIR", tmp_path / "archive-documents")
    archive = tmp_path / "attack.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("../outside.py", "NOT_AUTHORIZED")
    with SessionLocal() as db:
        archives = CodeArchiveService(db, "preview-kb", SimpleNamespace(enqueue=lambda _: None))
        source = archives.stage("attack.zip", archive, "test-user")
        with pytest.raises(ValueError, match="不安全"):
            archives.prepare(source)
        assert not source.config_json.get("source_preview")


@pytest.mark.parametrize("knowledge_base_id", ["preview-kb", "00000000-0000-0000-0000-000000000001"])
def test_sync_classification_never_ingests_derived_source_objects(db_engine, tmp_path, knowledge_base_id):
    from app.core.database import SessionLocal
    from app.core.knowledge_bases import object_prefix_for_knowledge_base
    from rag.indexing.index_manager import IndexManager

    prefix = object_prefix_for_knowledge_base(knowledge_base_id)
    original = "/".join(part for part in (prefix, "uploaded-document", "manual.txt") if part)
    internal_prefix = f"knowledge-bases/{knowledge_base_id}"
    paths = [
        original,
        f"{internal_prefix}/source-previews/document/uploaded-document/generation/files/hash.txt",
        f"{internal_prefix}/code/snapshot-1/readme.md",
        f"{internal_prefix}/code_uploads/source-1/content/notes.txt",
        f"code_uploads/{knowledge_base_id}/source-1/content/notes.txt",
        f"{prefix + '/' if prefix else ''}source-previews/legacy/preview.txt",
        f"{prefix + '/' if prefix else ''}uploaded-document/.versions/1/manual.txt",
        "knowledge-bases/another-kb/another-document/manual.txt",
    ]
    for relative in paths:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Only the uploaded original should enter the indexing corpus.", encoding="utf-8")
    with SessionLocal() as db:
        manager = IndexManager(db, knowledge_base_id=knowledge_base_id, embedding=object(), vector_provider=object())
        classification = manager.classify_files(tmp_path)
        assert [item["source_path"] for item in classification["added"]] == [original]
