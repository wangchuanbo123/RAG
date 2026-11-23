"""Parsed evidence is readable before vectors, with the same KB authorization."""

import hashlib
from types import SimpleNamespace

import pytest


@pytest.fixture
def published_source(client, tmp_path, monkeypatch):
    from app.adapters.local import LocalObjectStore
    from app.bootstrap import container
    from app.core.database import SessionLocal
    from app.core.knowledge_bases import DEFAULT_KNOWLEDGE_BASE_ID
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.staged_source_service import StagedSourceService
    from app.api.deps import get_current_user
    from app.main import app
    from app.models.user import User

    store = LocalObjectStore(tmp_path / "objects")
    providers = container.get_provider_container()
    monkeypatch.setattr(container, "get_provider_container", lambda: SimpleNamespace(**{**vars(providers), "object_store": store}))
    content = "\n".join(f"审批流程第{number}行，管理员批准后启用账号。" for number in range(1, 211))
    digest = hashlib.sha256(content.encode()).hexdigest()
    with SessionLocal() as db:
        db.add(KnowledgeDocument(id="pending-source", knowledge_base_id=DEFAULT_KNOWLEDGE_BASE_ID,
            source_path="pending-source/manual.md", original_filename="manual.md", file_hash=digest,
            current_version_no=1, status="pending", file_size=len(content.encode())))
        db.commit()
        pointer = StagedSourceService(db, DEFAULT_KNOWLEDGE_BASE_ID, object_store=store).publish_document(
            SimpleNamespace(document_id="pending-source", source_path="pending-source/manual.md",
                original_filename="manual.md", file_hash=digest, file_size=len(content.encode()), chunk_records=[
                    SimpleNamespace(content=content, chunk_index=0, page=0, section=None, metadata_json={})]))
        admin = db.query(User).filter(User.role == "admin").first()
        app.dependency_overrides[get_current_user] = lambda: admin
    yield client, DEFAULT_KNOWLEDGE_BASE_ID, pointer
    app.dependency_overrides.pop(get_current_user, None)


def test_source_detail_and_keyword_search_work_without_published_chunks(published_source):
    client, kb, pointer = published_source
    params = {"path": "documents/pending-source/chunk-0.txt", "input_hash": pointer["input_hash"],
              "revision": pointer["revision"], "max_lines": 100}
    response = client.get(f"/api/v1/knowledge-bases/{kb}/source-preview", params=params)
    assert response.status_code == 200
    assert response.json()["verified"] and response.json()["truncated"]
    assert response.json()["end_line"] == 100
    response = client.get(f"/api/v1/knowledge-bases/{kb}/source-preview", params={**params, "start_line": 101})
    assert response.status_code == 200 and response.json()["start_line"] == 101
    response = client.get(f"/api/v1/knowledge-bases/{kb}/search", params={"query": "审批流程"})
    assert response.status_code == 200
    assert response.json()[0]["source_state"] == "parsed"
    assert response.json()[0]["document_id"] == "pending-source"


def test_source_detail_rejects_stale_revision_and_traversal(published_source):
    client, kb, pointer = published_source
    url = f"/api/v1/knowledge-bases/{kb}/source-preview"
    assert client.get(url, params={"path": "documents/pending-source/chunk-0.txt", "input_hash": "stale"}).status_code == 404
    assert client.get(url, params={"path": "../.env", "input_hash": pointer["input_hash"]}).status_code == 404


def test_source_detail_applies_membership_and_immediate_deletion(published_source):
    client, kb, pointer = published_source
    from app.api.deps import get_current_user
    from app.main import app
    from app.core.database import SessionLocal
    from app.models.knowledge_document import KnowledgeDocument

    url = f"/api/v1/knowledge-bases/{kb}/source-preview"
    params = {"path": "documents/pending-source/chunk-0.txt", "input_hash": pointer["input_hash"]}
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="not-a-member", role="user")
    assert client.get(url, params=params).status_code == 403
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="test-admin", role="admin")
    with SessionLocal() as db:
        db.get(KnowledgeDocument, "pending-source").status = "pending_delete"
        db.commit()
    assert client.get(url, params=params).status_code == 404
