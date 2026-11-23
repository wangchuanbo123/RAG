from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import select


def _index(db, tmp_path, files, *, kb="source-tools-kb", revision="r1"):
    from app.adapters.local import LocalObjectStore
    from app.services.code_index_service import CodeIndexService

    root = tmp_path / f"source-{kb}"
    root.mkdir(exist_ok=True)
    for path, content in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
    store = LocalObjectStore(tmp_path / "objects")
    service = CodeIndexService(db, kb, object_store=store, task_queue=object())
    service.index_directory(root, revision=revision)
    return store, root


def test_source_read_verifies_full_long_symbol_and_ignores_live_changes(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    source = "def large_function():\n" + "".join(f"    step_{number} = {number}\n" for number in range(45)) + "    return step_44\n"
    with SessionLocal() as db:
        store, root = _index(db, tmp_path, {"main.py": source})
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        symbol = next(item for item in tools.list_symbols() if item["kind"] == "FUNCTION")
        assert "step_44" not in symbol["source_excerpt"]
        (root / "main.py").write_text("def changed():\n    return 'new checkout'\n", encoding="utf-8")
        result = tools.read_symbol(symbol)
        assert "return step_44" in result["content"]
        assert result["start_line"] == 1 and result["end_line"] == 47
        assert result["verified"] and result["source_complete"]
        assert result["content_hash"] == hashlib.sha256(source.encode()).hexdigest()


def test_source_tools_pin_revision_and_allow_incrementally_reused_objects(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_index_service import CodeIndexService
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, root = _index(db, tmp_path, {"main.py": "def target():\n    return 1\n", "other.py": "def other():\n    return 9\n"})
        old = CodeSourceService(db, "source-tools-kb", object_store=store)
        (root / "main.py").write_text("def target():\n    return 2\n", encoding="utf-8")
        CodeIndexService(db, "source-tools-kb", object_store=store, task_queue=object()).index_directory(root, revision="r2")
        new = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert old.snapshot_id != new.snapshot_id
        assert old.read("main.py")["content"].endswith("return 1")
        assert new.read("main.py")["content"].endswith("return 2")
        reused = new.read("other.py")
        assert reused["verified"] and reused["revision"] == "r2"


def test_grep_is_literal_and_maps_hits_to_innermost_symbols(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"main.py": "def fail():\n    raise ValueError('BAD.[TOKEN]')\n", "pkg/util.py": "def util():\n    return 2\n"})
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert {item["path"] for item in tools.glob("**/*.py")} == {"main.py", "pkg/util.py"}
        assert [item["path"] for item in tools.glob("pkg/*.py")] == ["pkg/util.py"]
        hits = tools.grep("bad.[token]")
        assert len(hits) == 1 and hits[0]["line"] == 2
        assert tools.grep("BAD.*") == []
        symbols = tools.symbols_for_hits(hits)
        assert len(symbols) == 1 and symbols[0]["qualified_name"] == "main.fail"
        assert tools.grep("return", path="main.py") == []


@pytest.mark.parametrize("path", ["../main.py", "/main.py", "C:/main.py", "pkg/../main.py", "pkg\\main.py", "main.py\x00"])
def test_source_tools_reject_paths_outside_snapshot(db_engine, tmp_path, path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"main.py": "def target():\n    return 1\n"})
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        with pytest.raises(ValueError):
            tools.read(path)
        with pytest.raises(ValueError):
            tools.glob(path)


def test_source_tools_report_missing_and_modified_objects(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeFile
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"main.py": "def target():\n    return 1\n"})
        row = db.scalar(select(CodeFile))
        store.put_bytes(row.object_key, b"corrupted")
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        with pytest.raises(ValueError, match="integrity"):
            tools.read("main.py")
        assert tools.diagnostics[0]["code"] == "source_integrity_mismatch"
        assert tools.grep("corrupted") == []
        store.delete(row.object_key)
        missing = CodeSourceService(db, "source-tools-kb", object_store=store)
        with pytest.raises(FileNotFoundError):
            missing.read("main.py")
        assert missing.diagnostics[0]["code"] == "source_object_missing"


def test_source_tools_block_cross_kb_snapshot_symbol_and_object_keys(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeFile
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"main.py": "def private():\n    return 1\n"}, kb="first")
        first = CodeSourceService(db, "first", object_store=store)
        private = first.list_symbols()[0]
        other = CodeSourceService(db, "second", snapshot_id=first.snapshot_id, object_store=store)
        assert other.snapshot_id == "" and other.glob() == []
        assert other.get_symbols([private["id"]]) == []
        with pytest.raises(FileNotFoundError):
            other.read_symbol(private)
        row = db.scalar(select(CodeFile))
        row.object_key = row.object_key.replace("knowledge-bases/first/", "knowledge-bases/second/")
        db.commit()
        with pytest.raises(ValueError, match="manifest"):
            first.read("main.py")


def test_document_scope_excludes_repo_files_and_non_ready_documents(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeFile, CodeSymbol
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"main.py": "def main():\n    return 1\n", "doc.py": "def from_doc():\n    return 2\n"})
        document = KnowledgeDocument(id="selected-doc", knowledge_base_id="source-tools-kb", source_path="manual.md",
                                     original_filename="manual.md", file_hash="doc-hash", status="ready")
        db.add(document)
        doc_file = db.scalar(select(CodeFile).where(CodeFile.path == "doc.py"))
        for symbol in db.scalars(select(CodeSymbol).where(CodeSymbol.file_id == doc_file.id)):
            symbol.metadata_json = {"document_source": {"document_id": document.id, "chunk_index": 0}}
        db.commit()
        scoped = CodeSourceService(db, "source-tools-kb", allowed_document_ids={document.id}, object_store=store)
        assert [item["path"] for item in scoped.glob()] == ["doc.py"]
        assert scoped.grep("return 1") == []
        with pytest.raises(FileNotFoundError):
            scoped.read("main.py")
        assert scoped.read("doc.py")["verified"]
        document.status = "deleted"
        db.commit()
        assert scoped.glob() == []
        with pytest.raises(FileNotFoundError):
            scoped.read("doc.py")
        unscoped = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert [item["path"] for item in unscoped.glob()] == ["main.py"]
        assert CodeSourceService(db, "source-tools-kb", allowed_document_ids=set(), object_store=store).glob() == []


def test_read_budgets_and_discovery_truncation_are_explicit(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services import code_source_service as module

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"a.py": "def a():\n    return 1\n", "z.py": "def z():\n    return 2\n"})
        monkeypatch.setattr(module, "MAX_DISCOVERY_FILES", 1)
        tools = module.CodeSourceService(db, "source-tools-kb", object_store=store)
        assert len(tools.glob()) == 1
        assert tools.diagnostics[0]["code"] == "source_file_budget_exhausted"
        assert tools.glob("z.py")[0]["path"] == "z.py"
        result = tools.read("a.py", start_line=1, end_line=2, max_lines=1)
        assert result["end_line"] == 1 and result["truncated"]
        with pytest.raises(ValueError):
            tools.read("a.py", start_line=10)
        with pytest.raises(ValueError):
            tools.read("a.py", start_line=2, end_line=1)


def test_source_tools_support_real_paths_containing_glob_metacharacters(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"pages/[id].ts": "export function page() { return 1; }\n"})
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert tools.read("pages/[id].ts")["verified"]
        assert tools.grep("return 1", path="pages/[id].ts")[0]["path"] == "pages/[id].ts"


def test_glob_and_grep_filter_before_the_256_source_file_budget(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    files = {f"a_{number:03}.py": "def unrelated():\n    return 0\n" for number in range(260)}
    files["z/target.py"] = "def sought():\n    return 'needle'\n"
    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, files)
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert [item["path"] for item in tools.glob("**/target.py")] == ["z/target.py"]
        assert tools.grep("needle", path="**/target.py")[0]["path"] == "z/target.py"
        assert tools.diagnostics == []


def test_glob_sql_narrowing_escapes_percent_underscore_and_applies_classes(db_engine, tmp_path):
    from app.core.database import SessionLocal
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {
            "a_100%.py": "def exact():\n    return 1\n",
            "ax1000.py": "def wrong():\n    return 2\n",
            "b_100%.py": "def another():\n    return 3\n",
            "symbol].py": "def bracket():\n    return 4\n",
        })
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        assert [item["path"] for item in tools.glob("a_100%.*")] == ["a_100%.py"]
        assert {item["path"] for item in tools.glob("[ab]_100%.*")} == {"a_100%.py", "b_100%.py"}
        assert [item["path"] for item in tools.glob("symbol[]].py")] == ["symbol].py"]


def test_source_cache_does_not_charge_same_object_twice_but_caps_new_objects(db_engine, tmp_path, monkeypatch):
    from app.core.database import SessionLocal
    from app.services import code_source_service as module

    source = "def target():\n    return 1\n"
    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"a.py": source, "b.py": source})
        monkeypatch.setattr(module, "MAX_DISCOVERY_BYTES", len(source.encode()))
        tools = module.CodeSourceService(db, "source-tools-kb", object_store=store)
        assert tools.read("a.py", start_line=1, max_lines=1)["verified"]
        assert tools.read("a.py", start_line=2, max_lines=1)["verified"]
        with pytest.raises(ValueError, match="byte budget"):
            tools.read("b.py")
        assert tools._bytes_read == len(source.encode())


@pytest.mark.parametrize("parser_version, complete", [
    ("code-parser-v1+doc-code-v1", False),
    ("code-parser-v1+doc-code-v2", False),
    ("code-parser-v1", False),
    ("code-parser-v1+doc-code-v3", True),
    ("code-parser-v1+doc-code-v4", True),
])
def test_document_source_completeness_requires_full_source_parser_version(db_engine, tmp_path, parser_version, complete):
    from app.core.database import SessionLocal
    from app.models.code_graph import CodeSnapshot, CodeSymbol
    from app.models.knowledge_document import KnowledgeDocument
    from app.services.code_source_service import CodeSourceService

    with SessionLocal() as db:
        store, _ = _index(db, tmp_path, {"doc.py": "def example():\n    return 1\n"})
        db.add(KnowledgeDocument(id="legacy-doc", knowledge_base_id="source-tools-kb", source_path="legacy.md",
                                 original_filename="legacy.md", file_hash="doc-hash", status="ready"))
        for symbol in db.scalars(select(CodeSymbol)):
            symbol.metadata_json = {"document_source": {"document_id": "legacy-doc", "chunk_index": 0}}
        db.scalar(select(CodeSnapshot)).parser_version = parser_version
        db.commit()
        tools = CodeSourceService(db, "source-tools-kb", object_store=store)
        result = tools.read("doc.py")
        assert result["source_complete"] is complete
        assert any(item["code"] == "source_document_excerpt_only" for item in tools.diagnostics) is not complete
