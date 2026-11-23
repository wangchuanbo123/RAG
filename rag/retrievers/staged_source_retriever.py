"""Retrieve published source text while vector and graph builds are pending.

The wrapper never parses uploads in the request path. Its source service reads
only immutable, authorized preview objects published by background preparation.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from time import perf_counter

from langchain_core.documents import Document

from rag.code_graph.query_plan import plan_code_query
from rag.retrieval_strategy import get_retrieval_policy
from rag.retrievers.diagnostics import RetrievalDocuments, diagnostic
from rag.retrievers.hybrid_retriever import weighted_rrf_fusion


class _KindScopedTools:
    """Expose one source kind to the shared, bounded read-only explorer."""

    def __init__(self, service, kind):
        self.service = service
        self.kind = kind
        self.revision = "每项来源均携带独立的已发布版本"

    def glob(self, pattern="*", *, limit=10):
        return self.service.glob(pattern, limit=limit, kind=self.kind)

    def grep(self, pattern, *, path=None, limit=10):
        return self.service.grep(pattern, path=path, limit=limit, kind=self.kind)

    def read(self, path, **options):
        # A model must discover a path through kind-scoped tools before read;
        # the underlying service additionally rechecks live source ownership.
        return self.service.read(path, **options)


class StagedSourceRetriever:
    def __init__(self, knowledge_base_id: str, *, kind="text", llm=None, primary=None):
        if kind not in {"text", "code"}:
            raise ValueError("Unsupported staged retrieval kind")
        self.knowledge_base_id = knowledge_base_id
        self.kind = kind
        self.llm = llm
        self.primary = primary

    def is_available(self):
        if self.kind == "text":
            return True
        from app.core.database import SessionLocal
        from app.repositories.code_graph_repository import CodeGraphRepository
        from app.services.staged_source_service import StagedSourceService

        with SessionLocal() as db:
            if CodeGraphRepository(db, self.knowledge_base_id).active_snapshot() is not None:
                return True
            service = StagedSourceService(db, self.knowledge_base_id)
            available = getattr(service, "has_sources", None)
            return bool(available(kind=self.kind) if callable(available) else service.glob("*", limit=1, kind=self.kind))

    def get_relevant_documents(self, query: str):
        return self.retrieve_with_options([query])

    def retrieve_with_options(
        self,
        queries: list[str],
        *,
        query_embedding=None,
        strategy="standard",
        allowed_document_ids: set[str] | None = None,
    ):
        if allowed_document_ids is not None and not allowed_document_ids:
            return RetrievalDocuments()
        queries = list(dict.fromkeys(query.strip() for query in queries if query and query.strip()))[:3]
        if not queries:
            return RetrievalDocuments()
        from app.core.database import SessionLocal
        from app.services.staged_source_service import StagedSourceService

        started = perf_counter()
        policy = get_retrieval_policy(strategy)
        limit = policy.code_k if self.kind == "code" else policy.bm25_k
        diagnostics = []
        primary = self._retrieve_primary(queries, query_embedding, strategy, allowed_document_ids, diagnostics)
        staged = []
        primary_checked = False
        staged_checked = False
        try:
            with SessionLocal() as db:
                primary = self._filter_primary_documents(primary, db)
                primary_checked = True
                service = StagedSourceService(db, self.knowledge_base_id, allowed_document_ids=allowed_document_ids)
                for query in queries:
                    staged.extend(service.search(query, limit=limit, kind=self.kind))
                staged = self._unique(staged, limit)
                staged.extend(self._explore(service, queries[-1], staged, primary, strategy, diagnostics, limit))
                staged = self._unique(staged, limit)
                validate = getattr(service, "validate_document", None)
                if callable(validate):
                    staged = [item for item in staged if validate(item)]
                staged_checked = True
                primary = self._filter_primary_documents(primary, db)
                versions = getattr(service, "source_versions", None)
                primary = self._exclude_superseded(primary, staged, db, versions() if callable(versions) else [])
                diagnostics.extend(service.diagnostics)
        except Exception as exc:
            # Retain formal retrieval if preparation storage is unavailable;
            # never expose storage paths or provider payloads to the user.
            diagnostics.append(diagnostic(self.kind, "degraded", "source_preview_" + type(exc).__name__))
            if not primary_checked:
                primary = []
            if not staged_checked:
                staged = []
        staged = [item for item in staged if allowed_document_ids is None or item.metadata.get("document_id") in allowed_document_ids]
        if staged:
            diagnostics = [{**item, "status": "skipped"} if item.get("code") == "no_active_snapshot" else item
                           for item in diagnostics]
        # Give explicitly published source matches room in the final context,
        # including when old formal retrieval already filled its candidate cap.
        ranked = [(staged, 1.0), (primary, 1.0)] if staged else [(primary, 1.0)]
        documents = weighted_rrf_fusion(ranked, candidate_k=policy.candidate_k)
        diagnostics.append(diagnostic(
            self.kind, "ok", "source_preview_retrieved", len(staged),
            (perf_counter() - started) * 1000,
            detail={"kind": self.kind, "independent_of_vectors": True},
        ))
        for document in documents:
            document.metadata["retrieval_diagnostics"] = [
                *(document.metadata.get("retrieval_diagnostics") or []), *diagnostics,
            ]
        return RetrievalDocuments(documents, diagnostics=diagnostics)

    def _filter_primary_documents(self, documents, db):
        """Ignore partial vector batches and revoked/mismatched document rows."""
        from sqlalchemy import select
        from app.models.knowledge_document import KnowledgeDocument

        candidates = [item for item in documents if not item.metadata.get("knowledge_base_id")
                      or item.metadata["knowledge_base_id"] == self.knowledge_base_id]
        identifiers = {str(item.metadata.get("document_id") or "") for item in candidates}
        identifiers = {value for value in identifiers if value and not value.startswith(("code:", "source-preview:"))}
        rows = {item.id: item for item in db.scalars(select(KnowledgeDocument).where(
            KnowledgeDocument.knowledge_base_id == self.knowledge_base_id,
            KnowledgeDocument.id.in_(identifiers),
        ).execution_options(populate_existing=True))} if identifiers else {}
        return [item for item in candidates if not item.metadata.get("document_id")
                or str(item.metadata["document_id"]).startswith(("code:", "source-preview:"))
                or (item.metadata["document_id"] in rows
                    and rows[item.metadata["document_id"]].status == "ready"
                    and (not item.metadata.get("file_hash") or item.metadata["file_hash"] == rows[item.metadata["document_id"]].file_hash))]

    def _retrieve_primary(self, queries, embedding, strategy, scope, diagnostics):
        if self.primary is None:
            return []
        try:
            method = getattr(self.primary, "retrieve_with_options", None)
            rows = method(queries, query_embedding=embedding, strategy=strategy, allowed_document_ids=scope) if callable(method) else [
                document for query in queries for document in self.primary.get_relevant_documents(query)
            ]
            diagnostics.extend(getattr(rows, "diagnostics", []))
            return [item for item in rows if scope is None or item.metadata.get("document_id") in scope]
        except Exception as exc:
            diagnostics.append(diagnostic(self.kind, "degraded", "primary_" + type(exc).__name__))
            return []

    @staticmethod
    def _unique(documents, limit):
        seen = set()
        results = []
        for item in documents:
            key = (item.metadata.get("knowledge_base_id"), item.metadata.get("chunk_id") or hashlib.sha256(item.page_content.encode()).hexdigest())
            if key not in seen:
                seen.add(key)
                results.append(item)
                if len(results) >= limit:
                    break
        return results

    def _explore(self, service, query, staged, primary, strategy, diagnostics, limit):
        from app.core import config

        if self.llm is None or strategy == "fast" or not getattr(config, "CODE_SOURCE_AGENT_ENABLED", True):
            return []
        plan = plan_code_query(query, strategy)
        # Ordinary text searches use deterministic lexical recall. A code
        # semantic question with no anchor can ask the planner to translate the
        # question into filenames and literal terms, without embedding access.
        fallback = self.kind == "code" and not staged and not primary
        if not plan.use_agent and not fallback:
            return []
        tools = _KindScopedTools(service, self.kind)
        files = tools.glob("*", limit=min(8, limit))
        if not files:
            return []
        from rag.code_graph.explorer import explore_code

        seeds = [{"path": item["path"], "qualified_name": item.get("display_path") or item.get("source") or item["path"], "start_line": 1}
                 for item in files]
        # Early sources have no graph. Their original-source versions remain
        # pinned by the source service; do not attach old graph relationships.
        exploration = explore_code(
            query, source_service=tools, seed_symbols=seeds, llm=self.llm,
            plan=replace(plan, use_agent=True, use_graph=False),
            max_steps=getattr(config, "CODE_SOURCE_AGENT_MAX_STEPS", 3),
        )
        for value in exploration.diagnostics:
            diagnostics.append({**value, "channel": self.kind,
                                "code": str(value.get("code", "")).replace("code_agent", "source_agent")})
        documents = []
        for window in exploration.source_windows[:limit]:
            # Re-read the live pointer before emitting evidence so deletion or
            # a version replacement during planning cannot revive stale text.
            try:
                current = tools.read(window["path"], start_line=window["start_line"], end_line=window["end_line"], max_lines=100)
            except (ValueError, FileNotFoundError, PermissionError):
                continue
            if current.get("content_hash") != window.get("content_hash") or current.get("revision") != window.get("revision"):
                diagnostics.append(diagnostic(self.kind, "degraded", "source_preview_changed"))
                continue
            documents.append(self._window_document(service, current))
        return documents

    def _window_document(self, service, window):
        convert = getattr(service, "document_for_read", None)
        if callable(convert):
            return convert(window, method="source_read")
        convert = getattr(service, "window_document", None)
        if callable(convert):
            return convert(window, kind=self.kind)
        metadata = dict(window.get("metadata") or {})
        metadata.update({key: window[key] for key in (
            "source", "document_id", "page", "revision", "source_state", "source_content_hash",
            "data_source_id", "source_relative_path", "chunk_index",
        ) if key in window})
        text = str(window.get("content") or "")
        digest = hashlib.sha256(text.encode()).hexdigest()
        metadata.update({"knowledge_base_id": self.knowledge_base_id,
                         "chunk_id": f'source-preview:{window["path"]}:{window["start_line"]}-{window["end_line"]}:{digest[:16]}',
                         "content_hash": digest, "source_verified": True, "_channel": self.kind,
                         "source_path": window["path"], "start_line": window["start_line"], "end_line": window["end_line"],
                         "retrieval_methods": ["source_read"]})
        if self.kind == "code":
            metadata["contains_code"] = True
            metadata["code_snippets"] = [{
                "content": text, "language": window.get("language", ""), "path": window["path"],
                "start_line": window["start_line"], "end_line": window["end_line"],
                "line_scope": "file", "revision": window.get("revision", ""),
                "origin": "document" if metadata.get("document_id") and not str(metadata["document_id"]).startswith("source:") else "repository",
                "verified": True, "source_complete": window.get("source_complete", True),
                "truncated": window.get("truncated", False), "is_verbatim": True,
                "content_hash": window.get("content_hash", ""),
            }]
        return Document(page_content=text, metadata=metadata)

    def _exclude_superseded(self, primary, staged, db, source_versions=()):
        """Never blend an older graph/source revision into a newer preview."""
        staged_documents = {item.metadata.get("document_id") for item in staged
                            if item.metadata.get("source_origin") == "document" or item.metadata.get("origin") == "document"}
        staged_hashes = {}
        for item in staged:
            staged_hashes.setdefault(item.metadata.get("document_id"), set()).add(item.metadata.get("source_content_hash"))
        by_source = {}
        for item in staged:
            source_id = item.metadata.get("data_source_id")
            if source_id:
                by_source.setdefault(source_id, []).append(item)
        versions_by_source = {item["data_source_id"]: item for item in source_versions if item.get("data_source_id")}
        document_versions = {item["document_id"]: item for item in source_versions if item.get("origin") == "document" and item.get("document_id")}
        if not staged_documents and not by_source and not versions_by_source and not document_versions:
            return primary
        from sqlalchemy import exists, select
        from app.models.code_graph import CodeFile, CodeSnapshot, CodeSymbol
        from rag.code_graph.parser import CodeParser

        snapshot_ids = {item.metadata.get("snapshot_id") for item in primary} - {None, ""}
        snapshots = {item.id: item for item in db.scalars(select(CodeSnapshot).where(
            CodeSnapshot.knowledge_base_id == self.knowledge_base_id, CodeSnapshot.id.in_(snapshot_ids),
        ))} if snapshot_ids else {}
        invalid_snapshots = set()
        for identifier, snapshot in snapshots.items():
            version = versions_by_source.get(snapshot.data_source_id)
            if version is None:
                continue
            manifest = {item.get("relative_path") or item.get("path"): item.get("content_hash") for item in version.get("files", [])}
            document_code = exists(select(CodeSymbol.id).where(
                CodeSymbol.file_id == CodeFile.id,
                CodeSymbol.metadata_json["document_source"]["document_id"].as_string().is_not(None),
            ))
            files = list(db.scalars(select(CodeFile).where(
                CodeFile.snapshot_id == identifier, CodeFile.knowledge_base_id == self.knowledge_base_id,
                ~document_code,
            )))
            # A graph's edges apply to its entire source revision, not merely
            # the matching function. Any changed graph file invalidates old
            # relationships in an answer based on the newly published source.
            parser = CodeParser()
            graph_manifest = {path: digest for path, digest in manifest.items() if path and parser.supported(path)}
            snapshot_manifest = {item.path: item.content_hash for item in files}
            if version.get("revision") != snapshot.revision or graph_manifest != snapshot_manifest:
                invalid_snapshots.add(identifier)
        results = []
        for item in primary:
            metadata = item.metadata
            if metadata.get("document_id") in staged_documents and (
                self.kind != "code" or not metadata.get("source_content_hash")
                or metadata["source_content_hash"] not in staged_hashes.get(metadata.get("document_id"), set())
            ):
                continue
            document_version = document_versions.get(metadata.get("document_id"))
            if self.kind == "code" and document_version is not None:
                current_hashes = {entry.get("content_hash") for entry in document_version.get("files", []) if entry.get("kind") == "code"}
                if metadata.get("source_content_hash") not in current_hashes:
                    # A document may already be ready for text retrieval while
                    # its next code graph is still queued. Only byte-identical
                    # current code blocks may use the older graph's evidence.
                    continue
            identifier = metadata.get("snapshot_id")
            if identifier in invalid_snapshots:
                continue
            snapshot = snapshots.get(identifier)
            source_id = metadata.get("data_source_id") or (snapshot.data_source_id if snapshot is not None else None)
            same_source = by_source.get(source_id, [])
            if same_source:
                matching = [candidate for candidate in same_source if candidate.metadata.get("source_relative_path") == metadata.get("source")]
                # Matching original bytes permit graph and source evidence to
                # coexist. A new version must not inherit old graph facts.
                if not matching or any(candidate.metadata.get("source_content_hash") != metadata.get("source_content_hash") for candidate in matching):
                    continue
            results.append(item)
        return results
