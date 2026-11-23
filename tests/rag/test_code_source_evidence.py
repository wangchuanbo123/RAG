"""Regression tests for complete document source objects and honest citations."""

import hashlib

from langchain_core.documents import Document


def test_document_source_manifest_preserves_code_after_parser_excerpt():
    from rag.code_graph.document_source import extract_document_code, manifest_for_document_chunks

    source = "def long_function():\n" + "\n".join(
        f"    value_{number} = {number}" for number in range(1, 65)
    ) + "\n    return value_64\n"
    parsed = extract_document_code([("document-1", 0, f"```python\n{source}```")])
    manifest, objects = manifest_for_document_chunks(parsed)

    assert len(manifest) == 1
    path, digest = manifest[0]
    assert objects[path].decode() == source
    assert digest == hashlib.sha256(source.encode()).hexdigest()
    assert "return value_64" not in parsed[0].symbols[0].source_excerpt
    assert "source_text" not in parsed[0].model_dump()


def test_code_context_keeps_version_and_unverified_evidence_limit():
    from rag.context.context_builder import build_context

    doc = Document(page_content="def run():\n    return 1", metadata={
        "source": "app/run.py", "_channel": "code", "chunk_id": "code-1",
        "snapshot_id": "snapshot-1", "revision": "commit-123", "start_line": 20,
        "end_line": 21, "source_verified": False, "source_complete": False,
    })
    context, sources = build_context([doc], max_tokens=2000)

    assert "代码版本：commit-123" in context
    assert "源码行：20–21" in context
    assert "未核验" in context and "归档不完整" in context
    assert sources[0]["revision"] == "commit-123"
    assert sources[0]["source_verified"] is False


def test_verified_snippet_provenance_survives_public_schema():
    from app.schemas.artifacts import CodeSnippet
    from rag.artifacts import collect_source_artifacts

    _, snippets = collect_source_artifacts([{"source": "main.py", "code_snippets": [{
        "content": "return 42", "path": "main.py", "line_scope": "file",
        "snapshot_id": "s1", "revision": "r1", "verified": True,
        "source_complete": True, "content_hash": "hash1", "truncated": True,
    }]}])
    public = CodeSnippet.model_validate(snippets[0]).model_dump()
    assert public["verified"] is True
    assert public["snapshot_id"] == "s1"
    assert public["content_hash"] == "hash1"
    assert public["truncated"] is True
