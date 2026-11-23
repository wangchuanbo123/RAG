"""Question-aware code discovery, snapshot source verification and graph navigation."""

from __future__ import annotations

import hashlib
import fnmatch
import re
from dataclasses import asdict
from time import perf_counter

from langchain_core.documents import Document

from app.core.config import CODE_SEARCH_K
from rag.code_graph.query_plan import plan_code_query
from rag.retrieval_strategy import get_retrieval_policy
from rag.retrievers.diagnostics import RetrievalDocuments, diagnostic


_NAVIGATION_RELATIONS = {"CALLS", "IMPORTS", "EXTENDS", "IMPLEMENTS", "OVERRIDES"}


class CodeGraphRetriever:
    def __init__(self, knowledge_base_id: str, *, llm=None):
        self.knowledge_base_id = knowledge_base_id
        self.llm = llm

    def get_relevant_documents(self, query: str):
        return self._retrieve(query, CODE_SEARCH_K)

    def retrieve_with_options(
        self,
        queries: list[str],
        *,
        query_embedding: list[float] | None = None,
        strategy: str = "standard",
        allowed_document_ids: set[str] | None = None,
    ):
        if allowed_document_ids is not None and not allowed_document_ids:
            return []
        return self._retrieve(
            " ".join(dict.fromkeys(queries)),
            get_retrieval_policy(strategy).code_k,
            query_embedding=query_embedding,
            allowed_document_ids=allowed_document_ids,
            strategy=strategy,
        )

    @staticmethod
    def _matches_path(path, pattern):
        if path == pattern or ("/" not in pattern and path.rsplit("/", 1)[-1] == pattern):
            return True
        return fnmatch.fnmatchcase(path if "/" in pattern else path.rsplit("/", 1)[-1], pattern) or (
            pattern.startswith("**/") and fnmatch.fnmatchcase(path, pattern[3:])
        )

    @staticmethod
    def _path_patterns(paths):
        return list(dict.fromkeys(pattern for path in paths
                                 for pattern in ([path, f"**/{path}"] if "/" not in path else [path])))

    @staticmethod
    def _merge_symbols(*groups, limit):
        merged = {}
        for group in groups:
            for item in group:
                identifier = item.get("id")
                if not identifier:
                    continue
                if identifier not in merged:
                    merged[identifier] = dict(item)
                    merged[identifier]["retrieval_methods"] = list(item.get("retrieval_methods") or ["lexical"])
                else:
                    methods = merged[identifier]["retrieval_methods"]
                    for method in item.get("retrieval_methods") or []:
                        if method not in methods:
                            methods.append(method)
        return list(merged.values())[:limit]

    @staticmethod
    def _authorize_symbols(source_service, symbols):
        """Hydrate against the pinned manifest, including ready document scope."""
        ranked = {item["id"]: item for item in symbols}
        return [{**item, **{key: ranked[item["id"]][key] for key in (
            "retrieval_methods", "retrieval_score", "vector_match_types",
        ) if key in ranked[item["id"]]}} for item in source_service.get_symbols(list(ranked))]

    def _exact_candidates(self, repository, sources, plan, limit, *, query=""):
        symbols, hits = [], []
        for term in plan.terms:
            rows = repository.search_symbols(
                term, limit, snapshot_id=sources.snapshot_id,
                allowed_document_ids=sources.allowed_document_ids,
            )
            if plan.paths:
                rows = [item for item in rows if any(
                    self._matches_path(item["path"], pattern)
                    for pattern in plan.paths
                )]
            for item in rows:
                item["retrieval_methods"] = ["exact_symbol"]
            symbols = self._merge_symbols(symbols, rows, limit=limit)
        symbols = self._authorize_symbols(sources, symbols)
        # A quoted error can happen to match a symbol; it still needs a literal
        # source search. Ordinary exact identifier lookups avoid a full scan.
        literal_terms = [term for term in plan.terms if not re.fullmatch(
            r"[A-Za-z_$][A-Za-z0-9_$]*(?:(?:::|\.)[A-Za-z_$][A-Za-z0-9_$]*)*", term,
        )]
        quoted = set(next(item for item in group if item) for group in re.findall(
            r'`([^`\n]+)`|"([^"\n]+)"|\'([^\'\n]+)\'|“([^”\n]+)”', query,
        ))
        if re.search(r"报错|异常信息|错误信息|error|exception", query, re.I):
            literal_terms.extend(term for term in plan.terms if term in quoted and term not in literal_terms)
        # English prose produces identifier-shaped words too. A semantic query
        # should reach the vector index before any repository-wide source scan,
        # preserving the source byte budget for verifying the actual matches.
        grep_terms = [] if plan.intent == "semantic" and not plan.paths and not literal_terms else (
            literal_terms or (plan.terms if not symbols or plan.paths else [])
        )
        for term in grep_terms:
            for pattern in self._path_patterns(plan.paths) or [None]:
                try:
                    matches = sources.grep(term, path=pattern, limit=limit)
                except ValueError:
                    continue
                seen_hits = {(hit["file_id"], hit["line"]) for hit in hits}
                hits.extend(hit for hit in matches if (hit["file_id"], hit["line"]) not in seen_hits)
                if len(hits) >= limit:
                    break
            if len(hits) >= limit:
                break
        rows = sources.symbols_for_hits(hits[:limit])
        for item in rows:
            item["retrieval_methods"] = ["source_grep"]
        symbols = self._merge_symbols(symbols, rows, limit=limit)
        # A path plus a term should first find that term inside the file. Only
        # use the broad file-symbol fallback when no targeted result is found.
        if not symbols and not hits:
            for pattern in self._path_patterns(plan.paths):
                try:
                    files = sources.glob(pattern, limit=limit)
                except ValueError:
                    continue
                rows = sources.list_symbols(file_ids=[item["file_id"] for item in files], limit=limit)
                for item in rows:
                    item["retrieval_methods"] = ["source_glob"]
                symbols = self._merge_symbols(symbols, rows, limit=limit)
        return symbols, hits[:limit]

    @staticmethod
    def _scoped_relations(repository, sources, identifiers, *, limit=40):
        authorized = sources.get_symbols(identifiers)
        if not authorized:
            return []
        rows = repository.symbol_relations([item["id"] for item in authorized], limit=limit)
        endpoints = list(dict.fromkeys(
            identifier for row in rows for identifier in (row["source"], row.get("target")) if identifier
        ))
        visible = {item["id"] for item in sources.get_symbols(endpoints)}
        return [row for row in rows
                if row["relation_type"] in _NAVIGATION_RELATIONS
                and row["source"] in visible
                and (not row.get("target") or row["target"] in visible)]

    def _expand_graph(self, repository, sources, symbols, *, hops, limit):
        # Reserve result slots for discovered callers/callees instead of letting
        # broad vector seeds consume the entire source-reading budget.
        by_id = {item["id"]: item for item in symbols[:max(1, limit // 2)]}
        frontier = list(by_id)
        facts = {}
        traversed = 0
        for depth in range(max(0, min(3, hops))):
            if not frontier:
                break
            rows = self._scoped_relations(repository, sources, frontier, limit=max(20, limit * 6))
            traversed = depth + 1
            new_ids = []
            for row in rows:
                facts.setdefault(row["id"], {**row, "hop": depth + 1})
                for identifier in (row["source"], row.get("target")):
                    if identifier and identifier not in by_id and identifier not in new_ids:
                        new_ids.append(identifier)
            frontier = []
            for item in sources.get_symbols(new_ids):
                if len(by_id) >= limit:
                    break
                item["retrieval_methods"] = ["code_graph"]
                by_id[item["id"]] = item
                frontier.append(item["id"])
        return CodeGraphRetriever._merge_symbols(list(by_id.values()), symbols, limit=limit), list(facts.values()), traversed

    def _retrieve(self, query, limit, query_embedding=None, allowed_document_ids=None, strategy="standard"):
        from app.core import config
        from app.core.database import SessionLocal
        from app.repositories.code_graph_repository import CodeGraphRepository
        from app.services.code_source_service import CodeSourceService
        from app.services.code_vector_service import CodeVectorService

        started = perf_counter()
        diagnostics = []
        plan = plan_code_query(query, strategy=strategy)
        max_lines = {"fast": 60, "standard": 100, "deep": 180}.get(strategy, 100)
        with SessionLocal() as db:
            repository = CodeGraphRepository(db, self.knowledge_base_id)
            snapshot = repository.active_snapshot()
            if snapshot is None:
                return RetrievalDocuments(diagnostics=[diagnostic("code", "degraded", "no_active_snapshot")])
            sources = CodeSourceService(
                db, self.knowledge_base_id, snapshot_id=snapshot.id,
                allowed_document_ids=allowed_document_ids,
            )
            diagnostics.append(diagnostic("code", "ok", "code_query_plan", detail={
                **asdict(plan), "snapshot_id": snapshot.id, "revision": snapshot.revision,
            }))
            symbols, hits = self._exact_candidates(repository, sources, plan, limit, query=query)
            # Natural language questions retain semantic recall. Precise lookups
            # use source/identifier matches directly and save an embedding call.
            if plan.intent != "exact" or not (symbols or hits):
                try:
                    if query_embedding is not None and not len(query_embedding):
                        raise ValueError("shared_embedding_unavailable")
                    semantic = CodeVectorService(db, self.knowledge_base_id).hybrid_search(
                        query, limit, query_embedding=query_embedding, diagnostics=diagnostics,
                        **({"allowed_document_ids": allowed_document_ids}
                           if allowed_document_ids is not None else {}),
                    )
                    # An activation during vector search must not combine two
                    # snapshots in one answer. Exact candidates stay pinned.
                    mismatched = [item for item in semantic if item.get("snapshot_id") != snapshot.id]
                    if mismatched:
                        diagnostics.append(diagnostic("code", "degraded", "code_snapshot_changed", len(mismatched)))
                    semantic = self._authorize_symbols(sources, semantic)
                    symbols = self._merge_symbols(symbols, semantic, limit=limit)
                except Exception as exc:
                    error = "shared_embedding_unavailable" if query_embedding is not None and not len(query_embedding) else "vector_" + type(exc).__name__
                    diagnostics.append(diagnostic("code", "degraded", error, len(symbols)))
                    fallback = repository.search_symbols(
                        query, limit, snapshot_id=snapshot.id, allowed_document_ids=allowed_document_ids,
                    )
                    symbols = self._merge_symbols(symbols, self._authorize_symbols(sources, fallback), limit=limit)
            relations = []
            if plan.use_graph:
                symbols, relations, hops = self._expand_graph(
                    repository, sources, symbols, hops=plan.graph_hops, limit=limit,
                )
                diagnostics.append(diagnostic("code", "ok", "code_graph_expansion", len(relations), detail={"hops": hops}))

            windows = []
            for hit in hits:
                try:
                    windows.append(sources.read(
                        hit["path"], start_line=max(1, hit["line"] - 6),
                        end_line=hit["line"] + 30, max_lines=max_lines,
                    ))
                except (ValueError, FileNotFoundError):
                    continue
            if plan.use_agent and self.llm is not None and getattr(config, "CODE_SOURCE_AGENT_ENABLED", True):
                from rag.code_graph.explorer import explore_code
                exploration = explore_code(
                    query, source_service=sources, seed_symbols=symbols, llm=self.llm, plan=plan,
                    max_steps=getattr(config, "CODE_SOURCE_AGENT_MAX_STEPS", 3),
                    relationships=lambda ids, limit=12: self._scoped_relations(repository, sources, ids, limit=limit),
                )
                windows.extend(exploration.source_windows)
                diagnostics.extend(exploration.diagnostics)
                additional = sources.get_symbols(exploration.symbol_ids)
                for item in additional:
                    item["retrieval_methods"] = ["agent_search"]
                symbols = self._merge_symbols(symbols, additional, limit=limit)

            source_documents = self._source_documents(db, symbols, windows)
            documents = []
            seen_windows = set()
            # A literal hit can be beyond the first source page of a long
            # function; keep its local evidence even when a symbol also matched.
            for window in windows:
                key = (window["path"], window["start_line"], window["end_line"])
                if key in seen_windows or len(documents) >= limit:
                    continue
                document_source = (window.get("metadata") or {}).get("document_source") or {}
                if document_source and document_source.get("document_id") not in source_documents:
                    continue
                seen_windows.add(key)
                documents.append(self._window_document(window, source_documents))
            for symbol in symbols:
                if len(documents) >= limit:
                    break
                try:
                    window = sources.read_symbol(symbol, max_lines=max_lines)
                except (ValueError, FileNotFoundError):
                    # Loss of permission/readiness is never an invitation to
                    # return an older in-memory excerpt from that document.
                    if not sources.get_symbols([symbol["id"]]):
                        continue
                    excerpt = symbol.get("source_excerpt") or ""
                    window = {
                        "path": symbol["path"], "language": symbol["language"], "content": excerpt,
                        "start_line": symbol["start_line"],
                        "end_line": symbol["start_line"] + max(0, len(excerpt.splitlines()) - 1),
                        "revision": snapshot.revision, "snapshot_id": snapshot.id,
                        "verified": False, "source_complete": False,
                        "truncated": bool(excerpt) and len(excerpt.splitlines()) < symbol["end_line"] - symbol["start_line"] + 1,
                        "metadata": symbol.get("metadata") or {},
                    }
                    diagnostics.append(diagnostic("code", "degraded", "source_excerpt_fallback", 1))
                facts = [row for row in relations if symbol["id"] in (row["source"], row.get("target"))][:12]
                documents.append(self._window_document(window, source_documents, symbol=symbol, facts=facts))
            # Tools and model calls can outlive a document's ready state. Recheck
            # the final evidence and graph endpoints after all source reads.
            ready_documents = self._source_documents(db, symbols, windows)
            identifiers = list(dict.fromkeys(
                identifier for doc in documents for fact in doc.metadata.get("code_relations", [])
                for identifier in (fact["source"], fact.get("target")) if identifier
            ))
            identifiers.extend(doc.metadata["symbol_id"] for doc in documents if doc.metadata.get("symbol_id"))
            visible = {item["id"] for item in sources.get_symbols(identifiers)}
            final_documents = []
            for doc in documents:
                if doc.metadata.get("source_origin") == "document" and doc.metadata["document_id"] not in ready_documents:
                    continue
                if doc.metadata.get("symbol_id") and doc.metadata["symbol_id"] not in visible:
                    continue
                old_facts = doc.metadata.get("code_relations") or []
                retained = [fact for fact in old_facts if fact["source"] in visible
                            and (not fact.get("target") or fact["target"] in visible)]
                if len(retained) != len(old_facts):
                    base = doc.page_content.rsplit("\n", len(old_facts))[0]
                    doc.page_content = "\n".join([base, *self._fact_lines(retained)])
                    doc.metadata["code_relations"] = retained
                    doc.metadata["content_hash"] = hashlib.sha256(doc.page_content.encode()).hexdigest()
                final_documents.append(doc)
            documents = final_documents
            diagnostics.extend(sources.diagnostics)
        verified = sum(bool(doc.metadata.get("source_verified")) for doc in documents)
        diagnostics.append(diagnostic("code", "ok", "code_source_verified", verified))
        degraded = any(item.get("status") in {"degraded", "error"} for item in diagnostics)
        diagnostics.append(diagnostic("code", "degraded" if degraded else "ok", "retrieved", len(documents), (perf_counter() - started) * 1000))
        return RetrievalDocuments(documents, diagnostics=diagnostics)

    def _source_documents(self, db, symbols, windows):
        from sqlalchemy import select
        from app.models.knowledge_document import KnowledgeDocument

        ids = {(item.get("metadata") or {}).get("document_source", {}).get("document_id")
               for item in [*symbols, *windows]} - {None, ""}
        return {item.id: item for item in db.scalars(select(KnowledgeDocument).where(
            KnowledgeDocument.knowledge_base_id == self.knowledge_base_id,
            KnowledgeDocument.id.in_(ids), KnowledgeDocument.status == "ready",
        ))} if ids else {}

    @staticmethod
    def _fact_lines(facts):
        return [f'{item["source_name"]} --{item["relation_type"]}--> {item["target_name"]}'
                + ("（静态关系尚未解析）" if item.get("resolution_status") != "resolved" else "") for item in facts]

    def _window_document(self, window, source_documents, *, symbol=None, facts=()):
        source_info = (window.get("metadata") or {}).get("document_source") or {}
        if symbol:
            source_info = (symbol.get("metadata") or {}).get("document_source") or source_info
        original_document = source_documents.get(source_info.get("document_id"))
        text = window.get("content") or ""
        verified = window.get("verified") is True
        complete = window.get("source_complete", verified) is True
        notice = "源码已按快照校验。" if verified else "源码对象未核验，仅引用索引摘录，可能不完整。"
        if not complete:
            notice += "此来源仅保留代码摘录，不能据此断言完整实现。"
        if window.get("truncated"):
            notice += "当前仅展示部分源码，未展示的行不能视为不存在。"
        heading = f'{symbol["kind"]} {symbol["qualified_name"]}' if symbol else f'源码 {window["path"]}'
        fact_lines = self._fact_lines(facts)
        content = "\n".join(filter(None, [
            heading, symbol.get("signature") if symbol else "",
            f'版本：{window.get("revision", "")}；文件：{window["path"]}:{window["start_line"]}-{window["end_line"]}',
            notice, f'功能摘要：{symbol["functional_summary"]}' if symbol and symbol.get("functional_summary") else "",
            text, *fact_lines,
        ]))
        chunk_id = f'code-symbol:{symbol["id"]}' if symbol else f'code-source:{window["snapshot_id"]}:{window["path"]}:{window["start_line"]}-{window["end_line"]}'
        snippet = {
            "content": text, "language": window.get("language", ""), "path": window["path"],
            "start_line": window["start_line"], "end_line": window["end_line"], "line_scope": "file",
            "revision": window.get("revision", ""), "origin": "document" if source_info else "repository",
            "snapshot_id": window["snapshot_id"],
            "document_id": source_info.get("document_id", ""), "chunk_index": source_info.get("chunk_index"),
            "symbol_id": symbol["id"] if symbol else "", "qualified_name": symbol.get("qualified_name", "") if symbol else "",
            "is_verbatim": True, "verified": verified, "source_complete": complete,
            "truncated": bool(window.get("truncated")), "content_hash": window.get("content_hash", ""),
        }
        return Document(page_content=content, metadata={
            "source": original_document.source_path if original_document else window["path"],
            "knowledge_base_id": self.knowledge_base_id,
            "document_id": source_info.get("document_id") or f'code:{window["snapshot_id"]}',
            "chunk_id": chunk_id, "content_hash": hashlib.sha256(content.encode()).hexdigest(),
            "symbol_id": symbol["id"] if symbol else "", "qualified_name": symbol.get("qualified_name", "") if symbol else "",
            "language": window.get("language", ""), "start_line": window["start_line"], "end_line": window["end_line"],
            "snapshot_id": window["snapshot_id"], "revision": window.get("revision", ""),
            "source_content_hash": window.get("content_hash", ""), "source_verified": verified,
            "source_origin": "document" if source_info else "repository",
            "source_complete": complete, "source_truncated": bool(window.get("truncated")),
            "code_relations": list(facts), "retrieval_score": symbol.get("retrieval_score") if symbol else None,
            "retrieval_methods": symbol.get("retrieval_methods", ["lexical"]) if symbol else ["source_read"],
            "vector_match_types": symbol.get("vector_match_types", []) if symbol else [],
            "functional_summary": symbol.get("functional_summary") if symbol else None,
            "summary_method": (symbol.get("metadata") or {}).get("summary_method") if symbol else None,
            "summary_diagnostic": (symbol.get("metadata") or {}).get("functional_summary_diagnostic") if symbol else None,
            "contains_code": bool(text), "code_snippets": [snippet] if text else [], "_channel": "code",
        })


def get_code_graph_retriever(knowledge_base_id: str, *, llm=None):
    from rag.retrievers.staged_source_retriever import StagedSourceRetriever

    # Source preparation is available before any active graph or code vector.
    # The wrapped retriever checks graph availability per request, so a cached
    # runtime also sees previews published while long model jobs are running.
    return StagedSourceRetriever(
        knowledge_base_id, kind="code", llm=llm,
        primary=CodeGraphRetriever(knowledge_base_id, llm=llm),
    )
