"""Publish parsed sources before embeddings, then search only immutable objects.

Preview pointers live in existing owner metadata. Publishing the pointer is the
only database mutation; readers never inspect a working directory or raw upload.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from pathlib import Path

from langchain_core.documents import Document
from sqlalchemy import select, update

from app.models.knowledge_base import KnowledgeDataSource
from app.models.knowledge_document import KnowledgeDocument
from rag.indexing.code_segments import iter_code_segments
from rag.retrievers.diagnostics import RetrievalDocuments, diagnostic


MAX_OWNERS = 256
MAX_FILES = 2048
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_PUBLISH_BYTES = 64 * 1024 * 1024
MAX_SEARCH_BYTES = 16 * 1024 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_READ_LINES = 200
MAX_READ_CHARS = 24000
_DOC_STATES = {"pending", "indexing", "processing", "ready", "failed", "parsed"}
_SOURCE_STATES = {"active", "preparing", "ready", "error", "failed", "fail"}
_LANGUAGES = {".py": "python", ".js": "javascript", ".ts": "typescript", ".tsx": "typescript",
              ".jsx": "javascript", ".java": "java", ".go": "go", ".rs": "rust", ".vue": "vue",
              ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".md": "markdown", ".sql": "sql"}
_SUFFIXES = {"python": "py", "javascript": "js", "typescript": "ts", "java": "java",
             "go": "go", "rust": "rs", "c": "c", "cpp": "cpp", "bash": "sh", "sql": "sql"}
_CODE_EXCLUDED_PARTS = {".git", ".hg", ".svn", "node_modules", "vendor", "dist", "build",
                        ".venv", "venv", "__pycache__", ".idea", ".vscode", "target"}
_CODE_TEXT_SUFFIXES = {".py", ".pyi", ".java", ".kt", ".kts", ".js", ".jsx", ".ts", ".tsx",
    ".go", ".rs", ".cs", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".php", ".rb",
    ".vue", ".svelte", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml", ".sql",
    ".sh", ".ps1", ".bat", ".css", ".scss", ".less", ".md", ".txt", ".html", ".htm", ".graphql", ".proto"}
_CODE_TEXT_NAMES = {"dockerfile", "makefile", "cmakelists.txt", ".gitignore", ".dockerignore"}
_CODE_SECRET_NAMES = {"credentials.json", "secrets.json", "service-account.json", "id_rsa", "id_ed25519"}


def safe_code_preview_path(path: str) -> bool:
    """One allowlist for every publisher, independent of its directory caller."""
    try:
        value = _safe_path(path)
    except ValueError:
        return False
    parts = value.lower().split("/")
    return not any(part in _CODE_EXCLUDED_PARTS or part.startswith(".env") for part in parts) and (
        parts[-1] not in _CODE_SECRET_NAMES
        and (Path(parts[-1]).suffix in _CODE_TEXT_SUFFIXES or parts[-1] in _CODE_TEXT_NAMES)
    )


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


def _safe_path(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise ValueError("Invalid source path")
    if "\\" in value or "\x00" in value or ":" in value or value.startswith("/") or any(
        part in {"", ".", ".."} for part in value.split("/")
    ):
        raise ValueError("Invalid source path")
    return value


def _positive(value, cap):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("Source limit must be positive")
    return min(value, cap)


class StagedSourceService:
    def __init__(self, db, knowledge_base_id: str, *, allowed_document_ids=None, object_store=None):
        self.db = db
        self.knowledge_base_id = knowledge_base_id
        self.allowed_document_ids = None if allowed_document_ids is None else frozenset(allowed_document_ids)
        self.object_store = object_store
        self.diagnostics: list[dict] = []
        self._cache: dict[tuple[str, str], bytes] = {}
        self._bytes_read = 0

    def _store(self):
        if self.object_store is None:
            from app.bootstrap.container import get_provider_container
            self.object_store = get_provider_container().object_store
        return self.object_store

    def _diag(self, code, *, status="degraded", count=0):
        if not any(item["code"] == code for item in self.diagnostics):
            self.diagnostics.append(diagnostic("source", status, code, count))

    def _base(self, origin, source_id):
        _safe_path(self.knowledge_base_id)
        _safe_path(source_id)
        if "/" in self.knowledge_base_id or "/" in source_id or origin not in {"document", "repository"}:
            raise ValueError("Invalid source identity")
        return f"knowledge-bases/{self.knowledge_base_id}/source-previews/{origin}/{source_id}/"

    def _owner(self, origin, source_id):
        model = KnowledgeDocument if origin == "document" else KnowledgeDataSource
        row = self.db.scalar(select(model).where(model.id == source_id, model.knowledge_base_id == self.knowledge_base_id)
                             .execution_options(populate_existing=True))
        if row is None:
            return None
        if origin == "document":
            if row.status not in _DOC_STATES or (self.allowed_document_ids is not None and row.id not in self.allowed_document_ids):
                return None
        elif row.status not in _SOURCE_STATES or self.allowed_document_ids is not None:
            return None
        return row

    @staticmethod
    def _pointer(owner, origin):
        data = owner.metadata_json if origin == "document" else owner.config_json
        return (data or {}).get("source_preview")

    def _valid_pointer(self, owner, origin):
        pointer = self._pointer(owner, origin)
        if not isinstance(pointer, dict) or pointer.get("schema_version") != 1 or pointer.get("status") != "ready":
            return None
        if pointer.get("origin") != origin or pointer.get("source_id") != owner.id:
            self._diag("source_preview_scope_mismatch")
            return None
        if origin == "document" and (pointer.get("registered_hash", pointer.get("input_hash")) != owner.file_hash or
                                      pointer.get("current_version_no") != owner.current_version_no):
            return None
        try:
            key = _safe_path(pointer["manifest_key"])
            if not key.startswith(self._base(origin, owner.id)) or not key.endswith("/manifest.json"):
                raise ValueError()
            if not re.fullmatch(r"[a-f0-9]{64}", pointer.get("content_hash", "")):
                raise ValueError()
            if not isinstance(pointer.get("size"), int) or not 0 < pointer["size"] <= MAX_MANIFEST_BYTES:
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            self._diag("source_preview_scope_mismatch")
            return None
        return pointer

    def _publish(self, owner, origin, files, *, input_hash, revision, version_no=None, truncated=False, registered_hash=None):
        entries, total = [], 0
        prefix = self._base(origin, owner.id)
        generation = _digest(_json({"input_hash": input_hash, "revision": revision, "version_no": version_no,
                                   "registered_hash": registered_hash,
                                   "files": [(item["path"], _digest(item["data"])) for item in files]}))
        for item in files:
            data = item["data"]
            if len(entries) >= MAX_FILES or len(data) > MAX_FILE_BYTES or total + len(data) > MAX_PUBLISH_BYTES:
                truncated = True
                continue
            total += len(data)
            content_hash = _digest(data)
            key = f"{prefix}{generation}/files/{content_hash}.txt"
            self._store().put_bytes(key, data)
            entry = {key: value for key, value in item.items() if key != "data"}
            entries.append({**entry, "object_key": key, "content_hash": content_hash, "size": len(data)})
        if not entries and origin == "document":
            raise ValueError("No readable source content to publish")
        manifest = {"schema_version": 1, "knowledge_base_id": self.knowledge_base_id, "origin": origin,
                    "source_id": owner.id, "input_hash": input_hash, "revision": revision,
                    "registered_hash": registered_hash, "current_version_no": version_no, "files": entries, "truncated": truncated}
        payload = _json(manifest)
        if len(payload) > MAX_MANIFEST_BYTES:
            raise ValueError("Source manifest exceeds publication budget")
        key = f"{prefix}{generation}/manifest.json"
        self._store().put_bytes(key, payload)
        pointer = {key: value for key, value in manifest.items() if key != "files"}
        pointer.update(status="ready", manifest_key=key, content_hash=_digest(payload), size=len(payload),
                       text_files=sum(item["kind"] == "text" for item in entries),
                       code_files=sum(item["kind"] == "code" for item in entries))
        # Recheck after writing objects: a replacement/deletion cannot publish a
        # stale pointer, and failed writes leave the existing pointer untouched.
        current = self._owner(origin, owner.id)
        if current is None or (origin == "document" and (current.file_hash != registered_hash or current.current_version_no != version_no)):
            raise ValueError("Source changed during preview publication")
        field = "metadata_json" if origin == "document" else "config_json"
        model = KnowledgeDocument if origin == "document" else KnowledgeDataSource
        conditions = [model.id == owner.id, model.knowledge_base_id == self.knowledge_base_id,
                      model.status.in_(_DOC_STATES if origin == "document" else _SOURCE_STATES)]
        if origin == "document":
            conditions.extend([model.file_hash == registered_hash, model.current_version_no == version_no])
        updated_metadata = {**(getattr(current, field) or {}), "source_preview": pointer}
        changed = self.db.execute(update(model).where(*conditions).values({field: updated_metadata})
                                  .execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            self.db.rollback()
            raise ValueError("Source changed during preview publication")
        self.db.commit()
        self.db.refresh(current)
        return pointer

    def publish_document(self, prepared, *, expected_version_no=None, allow_create=False):
        owner = self._owner("document", prepared.document_id)
        if owner is None and allow_create:
            existing = self.db.scalar(select(KnowledgeDocument).where(
                KnowledgeDocument.knowledge_base_id == self.knowledge_base_id,
                KnowledgeDocument.source_path == prepared.source_path))
            if existing is not None:
                raise ValueError("Document registration changed")
            owner = KnowledgeDocument(id=prepared.document_id, knowledge_base_id=self.knowledge_base_id,
                source_path=prepared.source_path, original_filename=prepared.original_filename,
                file_hash=prepared.file_hash, file_size=prepared.file_size, status="pending")
            self.db.add(owner)
            self.db.commit()
        if owner is None or owner.source_path != prepared.source_path or owner.file_hash != prepared.file_hash:
            raise ValueError("Document is not registered at this source revision")
        if expected_version_no is not None and owner.current_version_no != expected_version_no:
            raise ValueError("Document version changed during parsing")
        files = []
        chunks = getattr(prepared, "chunk_records", None) or []
        for chunk in chunks:
            text, index = chunk.content, chunk.chunk_index
            metadata = dict(chunk.metadata_json or {})
            base = {"document_id": owner.id, "source": owner.source_path, "filename": owner.original_filename,
                    "chunk_index": index, "page": chunk.page, "section": chunk.section,
                    "images": metadata.get("images", [])}
            files.append({**base, "path": f"documents/{owner.id}/chunk-{index}.txt", "kind": "text",
                          "language": "", "data": text.encode("utf-8")})
            for ordinal, segment in enumerate(iter_code_segments(text, min_block_lines=1, include_indented=False), 1):
                suffix = _SUFFIXES.get(segment.language or "", "txt")
                files.append({**base, "path": f"documents/{owner.id}/chunk-{index}-block-{ordinal}.{suffix}",
                    "kind": "code", "language": segment.language or "", "source_start_line": segment.start_line + (1 if segment.fence in {"```", "~~~"} else 0),
                    "data": (segment.text + "\n").encode("utf-8")})
        if not files:
            raise ValueError("No parsed document chunks to publish")
        original_hash = getattr(prepared, "source_content_hash", "") or prepared.file_hash
        if not isinstance(original_hash, str) or not original_hash:
            raise ValueError("Document original hash is unavailable")
        return self._publish(owner, "document", files, input_hash=original_hash,
                             revision=f"document-v{owner.current_version_no}:{original_hash[:12]}",
                             version_no=owner.current_version_no, registered_hash=prepared.file_hash)

    def publish_code(self, data_source_id, files: dict[str, bytes], *, revision="working-tree", truncated=False):
        owner = self._owner("repository", data_source_id)
        if owner is None:
            raise ValueError("Code data source is unavailable")
        entries = []
        total = 0
        for relative, data in sorted(files.items()):
            relative = _safe_path(relative)
            if not safe_code_preview_path(relative):
                continue
            if not isinstance(data, bytes):
                raise ValueError("Code source must contain bytes")
            if len(entries) >= MAX_FILES or len(data) > MAX_FILE_BYTES or total + len(data) > MAX_PUBLISH_BYTES:
                truncated = True
                continue
            if b"\x00" in data:
                continue
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            total += len(data)
            entries.append({"path": f"repositories/{owner.id}/{relative}", "relative_path": relative,
                            "source": relative, "filename": relative.rsplit("/", 1)[-1],
                            "kind": "code", "language": _LANGUAGES.get(Path(relative).suffix.lower(), ""), "data": data})
        input_hash = _digest(_json([(item["relative_path"], _digest(item["data"])) for item in entries]))
        return self._publish(owner, "repository", entries, input_hash=input_hash,
                             revision=str(revision)[:255], truncated=truncated)

    def _owners(self):
        if self.allowed_document_ids == frozenset():
            return []
        statement = select(KnowledgeDocument).where(KnowledgeDocument.knowledge_base_id == self.knowledge_base_id,
            KnowledgeDocument.status.in_(_DOC_STATES),
            KnowledgeDocument.metadata_json["source_preview"]["status"].as_string() == "ready")
        if self.allowed_document_ids is not None:
            statement = statement.where(KnowledgeDocument.id.in_(sorted(self.allowed_document_ids)))
        owners = [("document", owner) for owner in self.db.scalars(statement.order_by(KnowledgeDocument.updated_at.desc())
                  .limit(MAX_OWNERS + 1).execution_options(populate_existing=True))]
        if self.allowed_document_ids is None:
            owners += [("repository", owner) for owner in self.db.scalars(select(KnowledgeDataSource).where(
                KnowledgeDataSource.knowledge_base_id == self.knowledge_base_id,
                KnowledgeDataSource.status.in_(_SOURCE_STATES),
                KnowledgeDataSource.config_json["source_preview"]["status"].as_string() == "ready").order_by(KnowledgeDataSource.updated_at.desc())
                .limit(MAX_OWNERS + 1).execution_options(populate_existing=True))]
        if len(owners) > MAX_OWNERS:
            self._diag("source_owner_budget_exhausted")
        return owners[:MAX_OWNERS] if self.allowed_document_ids is not None else (
            [item for item in owners if item[0] == "document"][:MAX_OWNERS]
            + [item for item in owners if item[0] == "repository"][:MAX_OWNERS]
        )

    def has_sources(self, kind="text"):
        if kind not in {"text", "code", "all"}:
            raise ValueError("Invalid source kind")
        for origin, owner in self._owners():
            pointer = self._valid_pointer(owner, origin)
            if pointer and (pointer.get("text_files", 0) if kind == "text" else pointer.get("code_files", 0)
                            if kind == "code" else pointer.get("text_files", 0) + pointer.get("code_files", 0)):
                return True
        return False

    def _bytes(self, key, expected_hash, expected_size, *, manifest=False):
        cache_key = (key, expected_hash)
        if cache_key in self._cache:
            return self._cache[cache_key]
        cap = MAX_MANIFEST_BYTES if manifest else MAX_FILE_BYTES
        if not isinstance(expected_size, int) or not 0 <= expected_size <= cap:
            raise ValueError("Invalid source object size")
        if self._bytes_read + expected_size > MAX_SEARCH_BYTES:
            self._diag("source_preview_byte_budget_exhausted")
            raise ValueError("Source preview byte budget exhausted")
        try:
            with self._store().materialize(key) as path:
                with Path(path).open("rb") as stream:
                    value = stream.read(cap + 1)
        except OSError:
            self._diag("source_preview_object_missing")
            raise FileNotFoundError("Source preview object is unavailable") from None
        self._bytes_read += len(value)
        if len(value) != expected_size or len(value) > cap or _digest(value) != expected_hash:
            self._diag("source_preview_integrity_mismatch")
            raise ValueError("Source preview integrity mismatch")
        self._cache[cache_key] = value
        return value

    def _manifest(self, owner, origin, pointer):
        raw = self._bytes(pointer["manifest_key"], pointer["content_hash"], pointer["size"], manifest=True)
        value = json.loads(raw)
        if any(value.get(key) != pointer.get(key) for key in ("origin", "source_id", "input_hash", "revision", "current_version_no", "registered_hash")) or value.get("knowledge_base_id") != self.knowledge_base_id:
            self._diag("source_preview_scope_mismatch")
            raise ValueError("Source manifest identity mismatch")
        files = value.get("files")
        if not isinstance(files, list) or len(files) > MAX_FILES:
            raise ValueError("Invalid source manifest")
        if value.get("truncated"):
            self._diag("source_preview_publication_truncated")
        prefix = pointer["manifest_key"].removesuffix("manifest.json") + "files/"
        logical_prefix = f"documents/{owner.id}/" if origin == "document" else f"repositories/{owner.id}/"
        for item in files:
            if not isinstance(item, dict) or not _safe_path(item.get("path", "")).startswith(logical_prefix):
                raise ValueError("Source manifest path mismatch")
            key = _safe_path(item.get("object_key", ""))
            digest = item.get("content_hash", "")
            if not re.fullmatch(r"[a-f0-9]{64}", digest) or key != f"{prefix}{digest}.txt" or item.get("kind") not in {"text", "code"}:
                raise ValueError("Source object is outside its manifest")
        return value

    def _entries(self, kind="all", *, include_ready=True):
        if kind not in {"text", "code", "all"}:
            raise ValueError("Invalid source kind")
        result = []
        for origin, owner in self._owners():
            pointer = self._valid_pointer(owner, origin)
            if not pointer or (origin == "document" and owner.status == "ready" and kind == "text" and not include_ready):
                continue
            try:
                manifest = self._manifest(owner, origin, pointer)
            except (ValueError, KeyError, TypeError, FileNotFoundError):
                self._diag("source_preview_unavailable")
                continue
            for item in manifest["files"]:
                if kind == "all" or item["kind"] == kind:
                    result.append({**item, "origin": origin, "owner_id": owner.id, "pointer": pointer,
                                   "indexing_status": owner.status})
                    if len(result) >= MAX_FILES:
                        self._diag("source_preview_file_budget_exhausted")
                        return result
        return result

    def source_versions(self):
        versions = {}
        # Include an empty new source and a document whose new version removed
        # every code block, so retrieval can suppress a previous code graph.
        for origin, owner in self._owners():
            pointer = self._valid_pointer(owner, origin)
            if not pointer:
                continue
            try:
                self._manifest(owner, origin, pointer)
            except (ValueError, KeyError, TypeError, FileNotFoundError):
                continue
            versions[(origin, owner.id)] = {"origin": origin,
                "data_source_id": owner.id if origin == "repository" else "",
                "document_id": owner.id if origin == "document" else "",
                "current_version_no": pointer.get("current_version_no"),
                "input_hash": pointer["input_hash"], "revision": pointer["revision"],
                "truncated": bool(pointer.get("truncated")), "files": []}
        for entry in self._entries("all"):
            pointer = entry["pointer"]
            item = versions.setdefault((entry["origin"], entry["owner_id"]), {"origin": entry["origin"],
                "data_source_id": entry["owner_id"] if entry["origin"] == "repository" else "",
                "document_id": entry["owner_id"] if entry["origin"] == "document" else "",
                "current_version_no": pointer.get("current_version_no"),
                "input_hash": pointer["input_hash"], "revision": pointer["revision"],
                "truncated": bool(pointer.get("truncated")), "files": []})
            item["files"].append({key: entry.get(key) for key in (
                "path", "relative_path", "content_hash", "kind", "chunk_index", "source_start_line")})
        return list(versions.values())

    @staticmethod
    def _matches(entry, pattern):
        values = [entry["path"], entry.get("relative_path", ""), entry.get("filename", ""), entry.get("source", "")]
        return any(value and (value == pattern or fnmatch.fnmatchcase(value, pattern)
                             or (pattern.startswith("**/") and fnmatch.fnmatchcase(value, pattern[3:]))) for value in values)

    def glob(self, pattern="*", limit=20, kind="all"):
        pattern = _safe_path(pattern)
        maximum = _positive(limit, 100)
        return [{key: item.get(key) for key in ("path", "filename", "language", "kind", "owner_id", "origin")}
                for item in self._entries(kind) if self._matches(item, pattern)][:maximum]

    def _read_entry(self, entry, *, start_line=1, end_line=None, max_lines=100):
        start_line, maximum = _positive(start_line, 2**31 - 1), _positive(max_lines, MAX_READ_LINES)
        if end_line is not None and (isinstance(end_line, bool) or not isinstance(end_line, int) or end_line < start_line):
            raise ValueError("Invalid source line range")
        owner = self._owner(entry["origin"], entry["owner_id"])
        pointer = self._valid_pointer(owner, entry["origin"]) if owner is not None else None
        if pointer != entry["pointer"]:
            raise FileNotFoundError("Source revision is no longer available")
        data = self._bytes(entry["object_key"], entry["content_hash"], entry["size"])
        lines = data.decode("utf-8", errors="strict").splitlines()
        requested_end = end_line if end_line is not None else start_line + maximum - 1
        selected, size = [], 0
        for line in lines[start_line - 1:min(len(lines), requested_end, start_line + maximum - 1)]:
            if size + len(line) + 1 > MAX_READ_CHARS:
                break
            selected.append(line)
            size += len(line) + 1
        if not selected:
            raise ValueError("Source range is empty or exceeds the read budget")
        origin = entry["origin"]
        owner_after = self._owner(origin, entry["owner_id"])
        if owner_after is None or self._valid_pointer(owner_after, origin) != pointer:
            raise FileNotFoundError("Source authorization or revision changed")
        actual_end = start_line + len(selected) - 1
        return {**{key: entry.get(key) for key in ("path", "relative_path", "language", "page", "section", "chunk_index", "kind", "filename", "source_start_line")},
            "content": "\n".join(selected), "start_line": start_line, "end_line": actual_end,
            "source": entry.get("source", entry["path"]), "document_id": entry["owner_id"] if origin == "document" else "",
            "source_id": entry["owner_id"], "data_source_id": entry["owner_id"] if origin == "repository" else "",
            "origin": origin, "revision": pointer["revision"], "current_version_no": pointer.get("current_version_no"),
            "input_hash": pointer["input_hash"], "content_hash": entry["content_hash"],
            "source_state": "parsed" if origin == "document" else "source_ready", "verified": True,
            "source_complete": not pointer.get("truncated", False), "truncated": actual_end < len(lines),
            "total_lines": len(lines), "has_more": actual_end < len(lines),
            "indexing_status": owner_after.status,
            "metadata": {"images": entry.get("images", []), "document_source": {"document_id": entry["owner_id"], "chunk_index": entry.get("chunk_index")} if origin == "document" else {}}}

    def read(self, path, *, start_line=1, end_line=None, max_lines=100):
        path = _safe_path(path)
        parts = path.split("/")
        origin = {"documents": "document", "repositories": "repository"}.get(parts[0])
        entry = None
        if origin is not None and len(parts) >= 3:
            owner = self._owner(origin, parts[1])
            pointer = self._valid_pointer(owner, origin) if owner is not None else None
            if pointer:
                manifest = self._manifest(owner, origin, pointer)
                item = next((item for item in manifest["files"] if item["path"] == path), None)
                if item is not None:
                    entry = {**item, "origin": origin, "owner_id": owner.id, "pointer": pointer,
                             "indexing_status": owner.status}
        if entry is None:
            raise FileNotFoundError("Source path is unavailable in this knowledge base and scope")
        return self._read_entry(entry, start_line=start_line, end_line=end_line, max_lines=max_lines)

    def grep(self, pattern, *, path=None, limit=20, kind="all"):
        if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 512 or "\x00" in pattern:
            raise ValueError("Search requires a bounded literal")
        maximum = _positive(limit, 100)
        if path is not None:
            path = _safe_path(path)
        result = []
        for entry in self._entries(kind):
            if path is not None and not self._matches(entry, path):
                continue
            try:
                data = self._bytes(entry["object_key"], entry["content_hash"], entry["size"])
                for number, content in enumerate(data.decode("utf-8").splitlines(), 1):
                    if pattern.casefold() in content.casefold():
                        # A read rechecks live authorization before revealing a hit.
                        self._read_entry(entry, start_line=number, end_line=number, max_lines=1)
                        result.append({"path": entry["path"], "line": number, "content": content[:1000]})
                        if len(result) == maximum:
                            return result
            except (ValueError, FileNotFoundError, UnicodeDecodeError):
                continue
        return result

    def document_for_read(self, window, *, method="source_read"):
        if window.get("verified") is not True or not str(window.get("content") or "").strip():
            raise ValueError("Only verified source reads can become evidence")
        document_id = window.get("document_id") or f"source-preview:{window['source_id']}"
        kind = window.get("kind", "code" if window.get("origin") == "repository" else "text")
        metadata = {"knowledge_base_id": self.knowledge_base_id, "document_id": document_id,
            "chunk_id": f"source-preview:{window['source_id']}:{window['input_hash']}:{window['path']}:{window['start_line']}-{window['end_line']}",
            "source": window.get("source", window["path"]), "source_path": window["path"],
            "logical_source_path": window["path"], "source_id": window["source_id"],
            "source_origin": window.get("origin"),
            "source_relative_path": window.get("relative_path") or window["path"],
            "data_source_id": window.get("data_source_id", ""), "revision": window["revision"],
            "source_version_no": window.get("current_version_no"), "source_state": window["source_state"],
            "current_version_no": window.get("current_version_no"), "input_hash": window["input_hash"],
            "source_input_hash": window["input_hash"], "source_content_hash": window["content_hash"],
            "source_verified": True, "source_complete": window.get("source_complete", True),
            "source_truncated": window.get("truncated", False), "start_line": window["start_line"],
            "end_line": window["end_line"], "page": window.get("page"), "section": window.get("section"),
            "chunk_index": window.get("chunk_index"), "retrieval_methods": [method], "_channel": "code" if kind == "code" else "text",
            "images": (window.get("metadata") or {}).get("images", []), "contains_code": kind == "code",
            "indexing_status": window.get("indexing_status"), "code_snippets": []}
        if kind == "code":
            start_offset = (window.get("source_start_line") or 1) - 1 if window.get("origin") == "document" else 0
            metadata["code_snippets"] = [{"content": window["content"], "path": window["path"],
                "language": window.get("language") or "", "origin": "document" if window.get("origin") == "document" else "repository",
                "start_line": window["start_line"] + start_offset, "end_line": window["end_line"] + start_offset,
                "line_scope": "chunk" if window.get("origin") == "document" else "file", "revision": window["revision"],
                "verified": True, "is_verbatim": True, "source_complete": metadata["source_complete"],
                "truncated": metadata["source_truncated"], "content_hash": window["content_hash"],
                "source_state": window["source_state"], "current_version_no": window.get("current_version_no"),
                "input_hash": window["input_hash"],
                "document_id": window.get("document_id", ""), "chunk_index": window.get("chunk_index")}]
        state = "文档已解析，向量与图谱可能仍在处理。" if window["source_state"] == "parsed" else "源码已解包归档，向量与图谱可能仍在处理。"
        content = f"{state}\n版本：{window['revision']}\n{window['content']}"
        metadata["content_hash"] = _digest(content.encode("utf-8"))
        return Document(page_content=content, metadata=metadata)

    def validate_document(self, document):
        """Recheck evidence after model exploration without reopening its object."""
        meta = document.metadata
        origin, source_id = meta.get("source_origin"), meta.get("source_id")
        if origin not in {"document", "repository"} or not isinstance(source_id, str):
            return False
        owner = self._owner(origin, source_id)
        pointer = self._valid_pointer(owner, origin) if owner is not None else None
        return bool(pointer and pointer.get("input_hash") == meta.get("source_input_hash")
                    and pointer.get("revision") == meta.get("revision")
                    and pointer.get("current_version_no") == meta.get("source_version_no"))

    def search(self, query, limit=12, kind="text", include_ready=False):
        maximum = _positive(limit, 100)
        if kind not in {"text", "code"} or not isinstance(query, str):
            raise ValueError("Invalid source search")
        from rag.retrievers.bm25_retriever import _tokenize
        from rag.code_graph.query_plan import plan_code_query
        plan = plan_code_query(query)
        anchors = {term.casefold() for term in plan.terms}
        terms = list(dict.fromkeys([*plan.terms, *_tokenize(query[:4000])]))[:40]
        terms = [term.casefold() for term in terms if term.strip() and (len(term) >= 2 or term.casefold() in anchors)]
        candidates = []
        for entry in self._entries(kind, include_ready=include_ready):
            path_match = any(self._matches(entry, pattern) for pattern in plan.paths)
            try:
                lines = self._bytes(entry["object_key"], entry["content_hash"], entry["size"]).decode("utf-8").splitlines()
            except (ValueError, FileNotFoundError, UnicodeDecodeError):
                continue
            scored = [(sum(1 for term in terms if term in line.casefold()), index) for index, line in enumerate(lines)]
            best = max(scored, default=(0, 0))
            filename_match = sum(2 for term in terms if term in str(entry.get("filename", "")).casefold())
            score = best[0] + filename_match + (10 if path_match else 0)
            if score > 0:
                candidates.append((score, entry, best[1] + 1))
        result = []
        for _, entry, hit_line in sorted(candidates, key=lambda item: (-item[0], item[1]["path"]))[:maximum]:
            try:
                window = self._read_entry(entry, start_line=max(1, hit_line - 15), end_line=hit_line + 70, max_lines=100)
                result.append(self.document_for_read(window, method="source_grep" if kind == "code" else "source_keyword"))
            except (ValueError, FileNotFoundError):
                continue
        self._diag("source_preview_retrieved", status="ok", count=len(result))
        return RetrievalDocuments(result, diagnostics=list(self.diagnostics))
