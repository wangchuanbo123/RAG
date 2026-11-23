"""Independent authorization and revision-switch checks for parsed sources."""

import json
from types import SimpleNamespace

import pytest


def _source(db, tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.models.knowledge_base import KnowledgeDataSource
    from app.services.staged_source_service import StagedSourceService

    store = LocalObjectStore(tmp_path / "objects")
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(object_store=store))
    owner = KnowledgeDataSource(id="boundary-source", knowledge_base_id="boundary-kb", source_type="local_directory",
        name="Source boundary", status="active", config_json={})
    db.add(owner)
    db.commit()
    service = StagedSourceService(db, "boundary-kb", object_store=store)
    service.publish_code(owner.id, {"handler.py": b"def handle_request():\n    return 'OLD_PRIVATE_CONTENT'\n"}, revision="working-tree")
    return service, owner, store


@pytest.mark.parametrize("change", ["delete", "replace"])
def test_direct_read_rejects_revocation_or_source_switch_during_object_read(db_engine, tmp_path, monkeypatch, change):
    from app.core.database import SessionLocal
    from app.services.staged_source_service import StagedSourceService

    with SessionLocal() as db:
        service, owner, store = _source(db, tmp_path, monkeypatch)
        original = service._bytes
        changed = False

        def switch_after_read(key, *args, **kwargs):
            nonlocal changed
            data = original(key, *args, **kwargs)
            if "/files/" in key and not changed:
                changed = True
                if change == "delete":
                    owner.status = "disabled"
                    db.commit()
                else:
                    StagedSourceService(db, "boundary-kb", object_store=store).publish_code(owner.id, {
                        "handler.py": b"def handle_request():\n    return 'NEW_CONTENT'\n",
                    }, revision="working-tree")
            return data

        monkeypatch.setattr(service, "_bytes", switch_after_read)
        with pytest.raises(FileNotFoundError):
            service.read("repositories/boundary-source/handler.py")
        assert changed


@pytest.mark.parametrize("change", ["delete", "replace"])
def test_agent_exploration_cannot_return_stale_seed_or_read_after_source_change(db_engine, tmp_path, monkeypatch, change):
    from app.core import config
    from app.core.database import SessionLocal
    from app.services.staged_source_service import StagedSourceService
    from rag.retrievers.staged_source_retriever import StagedSourceRetriever

    monkeypatch.setattr(config, "CODE_SOURCE_AGENT_ENABLED", True)
    with SessionLocal() as db:
        service, owner, store = _source(db, tmp_path, monkeypatch)
        calls = 0

        def plan(prompt):
            nonlocal calls
            calls += 1
            if calls == 1:
                return json.dumps({"tool": "read", "arguments": {"path": "repositories/boundary-source/handler.py", "start_line": 1, "end_line": 2}})
            if change == "delete":
                owner.status = "disabled"
                db.commit()
            else:
                StagedSourceService(db, "boundary-kb", object_store=store).publish_code(owner.id, {
                    "handler.py": b"def handle_request():\n    return 'NEW_CONTENT'\n",
                }, revision="working-tree")
            return json.dumps({"tool": "finish", "arguments": {}})

        documents = StagedSourceRetriever("boundary-kb", kind="code", llm=SimpleNamespace(generate=plan)).retrieve_with_options(
            ["排查 handle_request 为什么失败"], strategy="deep",
        )
        assert calls >= 2
        assert not any("OLD_PRIVATE_CONTENT" in item.page_content for item in documents)


def test_direct_publisher_cannot_bypass_sensitive_file_policy(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal

    with SessionLocal() as db:
        service, owner, _ = _source(db, tmp_path, monkeypatch)
        service.publish_code(owner.id, {
            "handler.py": b"def handle_request():\n    return 1\n",
            ".env": b"CREDENTIAL_MUST_NOT_SEARCH=1",
            "config/.env.production": b"CREDENTIAL_MUST_NOT_SEARCH=1",
            "credentials.json": b'{"token":"CREDENTIAL_MUST_NOT_SEARCH"}',
            ".git/config": b"CREDENTIAL_MUST_NOT_SEARCH",
            "secret.pem": b"CREDENTIAL_MUST_NOT_SEARCH",
        })
        assert not service.grep("CREDENTIAL_MUST_NOT_SEARCH", kind="code")
        assert service.grep("handle_request", kind="code")


@pytest.mark.parametrize("change", ["delete", "new_version"])
def test_document_read_rechecks_current_version_and_delete_state(db_engine, tmp_path, monkeypatch, change):
    from app.adapters.local import LocalObjectStore
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.staged_source_service import StagedSourceService

    store = LocalObjectStore(tmp_path / "objects")
    with SessionLocal() as db:
        owner = KnowledgeDocument(id="boundary-document", knowledge_base_id="boundary-kb", source_path="manual.txt",
            original_filename="manual.txt", file_hash="registered-source-hash", file_size=20, status="pending", current_version_no=1)
        db.add(owner)
        db.commit()
        service = StagedSourceService(db, "boundary-kb", object_store=store)
        prepared = SimpleNamespace(document_id=owner.id, source_path=owner.source_path, original_filename=owner.original_filename,
            file_hash=owner.file_hash, file_size=20, chunk_records=[SimpleNamespace(content="OLD_DOCUMENT_CONTENT", chunk_index=0,
                page=0, section=None, metadata_json={})])
        service.publish_document(prepared)
        original = service._bytes
        changed = False

        def switch_after_read(key, *args, **kwargs):
            nonlocal changed
            data = original(key, *args, **kwargs)
            if "/files/" in key and not changed:
                changed = True
                if change == "delete":
                    owner.status = "pending_delete"
                else:
                    owner.file_hash = "new-document-hash"
                    owner.current_version_no = 2
                db.commit()
            return data

        monkeypatch.setattr(service, "_bytes", switch_after_read)
        with pytest.raises(FileNotFoundError):
            service.read("documents/boundary-document/chunk-0.txt")
        assert changed
