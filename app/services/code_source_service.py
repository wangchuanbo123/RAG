"""Read-only code discovery over immutable, authorized snapshot objects.

These tools deliberately use the indexed objects rather than a live checkout.
Every operation stays in the knowledge base and snapshot selected at creation.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from pathlib import Path

from sqlalchemy import and_, exists, or_, select

from app.core.config import CODE_MAX_FILE_SIZE_MB
from app.models.code_graph import CodeFile, CodeSymbol
from app.models.knowledge_document import KnowledgeDocument
from app.repositories.code_graph_repository import CodeGraphRepository


MAX_DISCOVERY_FILES = 256
MAX_DISCOVERY_PATHS = 8192
MAX_DISCOVERY_BYTES = 16 * 1024 * 1024
MAX_FILE_BYTES = min(max(1, CODE_MAX_FILE_SIZE_MB), 8) * 1024 * 1024
MAX_TOOL_RESULTS = 100
MAX_READ_LINES = 200
MAX_READ_CHARS = 24000


class CodeSourceService:
    def __init__(self, db, knowledge_base_id: str, *, snapshot_id: str | None = None,
                 allowed_document_ids: set[str] | None = None, object_store=None):
        self.db = db
        self.knowledge_base_id = knowledge_base_id
        self.allowed_document_ids = (
            None if allowed_document_ids is None else frozenset(allowed_document_ids)
        )
        repository = CodeGraphRepository(db, knowledge_base_id)
        snapshot = repository.get_snapshot(snapshot_id) if snapshot_id else repository.active_snapshot()
        if snapshot is not None and snapshot.status not in {"active", "superseded"}:
            snapshot = None
        self.snapshot_id = snapshot.id if snapshot else ""
        self.revision = snapshot.revision if snapshot else ""
        self.parser_version = snapshot.parser_version if snapshot else ""
        self.object_store = object_store
        self.diagnostics: list[dict] = []
        self._cache: dict[str, tuple[str, ...]] = {}
        self._bytes_read = 0

    def _diagnostic(self, code: str) -> None:
        if not any(item["code"] == code for item in self.diagnostics):
            self.diagnostics.append({"channel": "code", "status": "degraded", "code": code,
                                     "count": 0, "elapsed_ms": 0})

    @staticmethod
    def _path(value: str, *, pattern: bool = False) -> str:
        if not isinstance(value, str) or not value or len(value) > 1024:
            raise ValueError("Invalid snapshot path")
        if "\\" in value or "\x00" in value or ":" in value or value.startswith("/"):
            raise ValueError("Invalid snapshot path")
        if any(part in {"", ".", ".."} for part in value.split("/")):
            raise ValueError("Invalid snapshot path")
        return value

    def _symbol_scope(self):
        document_id = CodeSymbol.metadata_json["document_source"]["document_id"].as_string()
        ready_document = exists(select(KnowledgeDocument.id).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.knowledge_base_id == self.knowledge_base_id,
            KnowledgeDocument.status == "ready",
        ))
        if self.allowed_document_ids is None:
            return or_(document_id.is_(None), ready_document)
        return and_(document_id.in_(sorted(self.allowed_document_ids)), ready_document)

    def _file_statement(self):
        eligible_symbol = exists(select(CodeSymbol.id).where(
            CodeSymbol.file_id == CodeFile.id,
            CodeSymbol.knowledge_base_id == self.knowledge_base_id,
            CodeSymbol.snapshot_id == self.snapshot_id,
            self._symbol_scope(),
        ))
        return select(CodeFile).where(
            CodeFile.knowledge_base_id == self.knowledge_base_id,
            CodeFile.snapshot_id == self.snapshot_id,
            eligible_symbol,
        )

    def _files(self, pattern: str = "*") -> list[CodeFile]:
        pattern = self._path(pattern, pattern=True)
        if not self.snapshot_id or self.allowed_document_ids == frozenset():
            return []
        statement = self._file_statement()
        # A real filename may contain glob metacharacters, e.g. Next.js [id].ts.
        # Prefer that exact manifest path before interpreting it as a pattern.
        exact = self.db.scalar(statement.where(CodeFile.path == pattern))
        if exact is not None:
            return [exact]
        if not any(char in pattern for char in "*?["):
            statement = statement.where(CodeFile.path == pattern)
        else:
            alternatives = [pattern]
            if pattern.startswith("**/"):
                alternatives.append(pattern[3:])
            statement = statement.where(or_(*[
                CodeFile.path.like(self._sql_glob(item), escape="!")
                for item in alternatives
            ]))
        # Narrow by the requested glob in SQL before limiting source files. A
        # metadata scan is separately bounded because bracket classes and SQLite
        # LIKE case folding require the final fnmatch check in Python.
        rows = list(self.db.scalars(statement.order_by(CodeFile.path).limit(MAX_DISCOVERY_PATHS + 1)))
        if len(rows) > MAX_DISCOVERY_PATHS:
            self._diagnostic("source_path_budget_exhausted")
        matching = [row for row in rows[:MAX_DISCOVERY_PATHS]
                    if fnmatch.fnmatchcase(row.path, pattern)
                    or (pattern.startswith("**/") and fnmatch.fnmatchcase(row.path, pattern[3:]))]
        if len(matching) > MAX_DISCOVERY_FILES:
            self._diagnostic("source_file_budget_exhausted")
        return matching[:MAX_DISCOVERY_FILES]

    @staticmethod
    def _sql_glob(pattern: str) -> str:
        """Portable LIKE superset of fnmatch, with SQL wildcard literals escaped."""
        result = []
        position = 0
        while position < len(pattern):
            char = pattern[position]
            if char == "*":
                result.append("%")
            elif char == "?":
                result.append("_")
            elif char == "[":
                end = position + 1
                if end < len(pattern) and pattern[end] == "!":
                    end += 1
                if end < len(pattern) and pattern[end] == "]":
                    end += 1
                end = pattern.find("]", end)
                if end >= 0:
                    result.append("_")
                    position = end
                else:
                    result.append("[")
            else:
                result.append("!" + char if char in "!%_" else char)
            position += 1
        return "".join(result)

    @staticmethod
    def _limit(value: int, cap: int) -> int:
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError("Tool limit must be a positive integer")
        return min(value, cap)

    def glob(self, pattern: str = "*", limit: int = 20) -> list[dict]:
        limit = self._limit(limit, MAX_TOOL_RESULTS)
        files = self._files(pattern)
        return [{"file_id": item.id, "path": item.path, "language": item.language}
                for item in files[:limit]]

    def _file(self, path: str) -> CodeFile:
        path = self._path(path)
        row = self.db.scalar(self._file_statement().where(CodeFile.path == path))
        if row is None:
            raise FileNotFoundError("Code file is unavailable in the authorized snapshot")
        return row

    def _lines(self, row: CodeFile) -> tuple[str, ...]:
        if row.id in self._cache:
            return self._cache[row.id]
        if not row.object_key:
            self._diagnostic("source_object_missing")
            raise FileNotFoundError("Snapshot source object is unavailable")
        # Reused files may point at an older snapshot object. Its knowledge base
        # and file path must still match this manifest entry exactly.
        key = self._path(row.object_key)
        prefix = f"knowledge-bases/{self.knowledge_base_id}/code/"
        relative = key.removeprefix(prefix)
        if not key.startswith(prefix) or "/" not in relative or relative.split("/", 1)[1] != row.path:
            self._diagnostic("source_object_scope_mismatch")
            raise ValueError("Snapshot source object is outside its manifest")
        if row.file_size > MAX_FILE_BYTES or row.file_size < 0:
            self._diagnostic("source_file_too_large")
            raise ValueError("Snapshot source exceeds the file budget")
        if self._bytes_read + row.file_size > MAX_DISCOVERY_BYTES:
            self._diagnostic("source_byte_budget_exhausted")
            raise ValueError("Snapshot source byte budget exhausted")
        if self.object_store is None:
            from app.bootstrap.container import get_provider_container
            self.object_store = get_provider_container().object_store
        try:
            with self.object_store.materialize(key) as materialized:
                with Path(materialized).open("rb") as stream:
                    data = stream.read(MAX_FILE_BYTES + 1)
        except (FileNotFoundError, OSError):
            self._diagnostic("source_object_missing")
            raise FileNotFoundError("Snapshot source object is unavailable") from None
        self._bytes_read += len(data)
        if len(data) > MAX_FILE_BYTES or len(data) != row.file_size or hashlib.sha256(data).hexdigest() != row.content_hash:
            self._diagnostic("source_integrity_mismatch")
            raise ValueError("Snapshot source failed manifest integrity verification")
        lines = tuple(data.decode("utf-8", errors="replace").splitlines())
        self._cache[row.id] = lines
        return lines

    def grep(self, pattern: str, *, path: str | None = None, limit: int = 20) -> list[dict]:
        if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > 512 or "\x00" in pattern:
            raise ValueError("Search requires a bounded non-empty literal")
        limit = self._limit(limit, MAX_TOOL_RESULTS)
        matches = []
        needle = pattern.casefold()
        for row in self._files(path or "*"):
            try:
                lines = self._lines(row)
            except (ValueError, FileNotFoundError):
                continue
            for number, content in enumerate(lines, 1):
                if needle in content.casefold():
                    matches.append({"file_id": row.id, "path": row.path,
                                    "line": number, "content": content[:1000]})
                    if len(matches) >= limit:
                        return matches
        return matches

    def read(self, path: str, *, start_line: int = 1, end_line: int | None = None,
             max_lines: int = 100) -> dict:
        start_line = self._limit(start_line, 2**31 - 1)
        max_lines = self._limit(max_lines, MAX_READ_LINES)
        if end_line is not None and (not isinstance(end_line, int) or isinstance(end_line, bool) or end_line < start_line):
            raise ValueError("Invalid source line range")
        row = self._file(path)
        lines = self._lines(row)
        requested_end = end_line if end_line is not None else start_line + max_lines - 1
        end = min(len(lines), requested_end, start_line + max_lines - 1)
        selected: list[str] = []
        size = 0
        for line in lines[start_line - 1:end]:
            if size + len(line) + 1 > MAX_READ_CHARS:
                if not selected:
                    self._diagnostic("source_line_too_large")
                    raise ValueError("Source line exceeds the read budget")
                break
            selected.append(line)
            size += len(line) + 1
        actual_end = start_line + len(selected) - 1
        if not selected:
            raise ValueError("Requested source range is outside the snapshot file")
        symbols = self.list_symbols(file_ids=[row.id], limit=1)
        metadata = symbols[0].get("metadata", {}) if symbols else {}
        document_version = re.search(r"(?:^|\+)doc-code-v(\d+)(?:$|\+)", self.parser_version)
        source_complete = not metadata.get("document_source") or bool(
            document_version and int(document_version.group(1)) >= 3
        )
        if not source_complete:
            self._diagnostic("source_document_excerpt_only")
        return {"file_id": row.id, "path": row.path, "language": row.language,
                "content": "\n".join(selected), "start_line": start_line, "end_line": actual_end,
                "revision": self.revision, "snapshot_id": self.snapshot_id,
                "content_hash": row.content_hash, "verified": True,
                "source_complete": source_complete,
                "truncated": actual_end < min(requested_end, len(lines)),
                "metadata": metadata}

    def read_symbol(self, symbol: dict, *, max_lines: int = 100) -> dict:
        authorized = self.get_symbols([symbol.get("id", "")])
        if not authorized:
            raise FileNotFoundError("Code symbol is unavailable in the authorized snapshot")
        item = authorized[0]
        return self.read(item["path"], start_line=item["start_line"],
                         end_line=item["end_line"], max_lines=max_lines)

    def list_symbols(self, *, file_ids: list[str] | None = None, limit: int = 100) -> list[dict]:
        limit = self._limit(limit, 1000)
        statement = self._symbol_statement()
        if file_ids is not None:
            statement = statement.where(CodeSymbol.file_id.in_(file_ids[:MAX_DISCOVERY_FILES]))
        rows = self.db.execute(statement.order_by(CodeFile.path, CodeSymbol.start_line, CodeSymbol.id).limit(limit)).all()
        return [CodeGraphRepository._symbol_dict(*row) for row in rows]

    def _symbol_statement(self):
        return select(CodeSymbol, CodeFile.path, CodeFile.language).join(
            CodeFile, CodeFile.id == CodeSymbol.file_id,
        ).where(
            CodeSymbol.knowledge_base_id == self.knowledge_base_id,
            CodeSymbol.snapshot_id == self.snapshot_id,
            CodeFile.knowledge_base_id == self.knowledge_base_id,
            CodeFile.snapshot_id == self.snapshot_id,
            self._symbol_scope(),
        )

    def get_symbols(self, ids: list[str]) -> list[dict]:
        unique = list(dict.fromkeys(ids))[:1000]
        if not unique:
            return []
        rows = self.db.execute(self._symbol_statement().where(CodeSymbol.id.in_(unique))).all()
        by_id = {row[0].id: CodeGraphRepository._symbol_dict(*row) for row in rows}
        return [by_id[identifier] for identifier in unique if identifier in by_id]

    def symbols_for_hits(self, hits: list[dict]) -> list[dict]:
        result = []
        seen = set()
        for hit in hits[:MAX_TOOL_RESULTS]:
            if not isinstance(hit.get("line"), int):
                continue
            statement = self._symbol_statement().where(
                CodeSymbol.file_id == hit.get("file_id"),
                CodeSymbol.start_line <= hit["line"], CodeSymbol.end_line >= hit["line"],
            ).order_by((CodeSymbol.kind == "FILE"), (CodeSymbol.end_line - CodeSymbol.start_line), CodeSymbol.id).limit(1)
            row = self.db.execute(statement).first()
            if row is not None and row[0].id not in seen:
                seen.add(row[0].id)
                result.append(CodeGraphRepository._symbol_dict(*row))
        return result
