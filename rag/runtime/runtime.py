"""Lazy runtime dependency container for the RAG workflow."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock
from typing import Any

from app.bootstrap.container import get_provider_container
from app.core.database import SessionLocal
from app.core.knowledge_bases import DEFAULT_KNOWLEDGE_BASE_ID
from app.repositories.knowledge_repository import KnowledgeRepository
from rag.providers.interfaces import (
    LLMProvider,
    Reranker,
    Retriever,
    VectorIndexRef,
)
from rag.retrievers.hybrid_retriever import create_hybrid_retriever
from rag.indexing.profiles import index_ref

logger = logging.getLogger(__name__)

_runtime_lock = Lock()


def _lexical_sources_available(knowledge_base_id: str) -> bool:
    from app.services.staged_source_service import StagedSourceService
    from app.repositories.code_graph_repository import CodeGraphRepository

    with SessionLocal() as db:
        sources = StagedSourceService(db, knowledge_base_id)
        return (sources.has_sources(kind="text") or sources.has_sources(kind="code")
                or CodeGraphRepository(db, knowledge_base_id).active_snapshot() is not None)


class _UnavailableVectorStore:
    """Keep lexical retrieval available without exposing provider error bodies."""

    def __init__(self, code: str):
        self.code = code

    def similarity_search_with_relevance_scores(self, *args, **kwargs):
        raise RuntimeError(self.code)

    similarity_search_by_vector_with_relevance_scores = similarity_search_with_relevance_scores


@dataclass(frozen=True)
class RAGRuntime:
    llm: LLMProvider
    retriever: Retriever
    reranker: Reranker
    knowledge_base_id: str = DEFAULT_KNOWLEDGE_BASE_ID
    index_signature: str | None = None
    rewrite_llm: LLMProvider | None = None
    router_llm: LLMProvider | None = None
    graph_retriever: Retriever | None = None
    code_retriever: Retriever | None = None
    embedding_model: Any | None = None


@lru_cache(maxsize=32)
def get_runtime(
    knowledge_base_id: str = DEFAULT_KNOWLEDGE_BASE_ID,
) -> RAGRuntime:
    print("初始化 RAG 系统...")

    providers = get_provider_container()
    try:
        embedding = providers.embedding.get_model()
    except Exception:
        if not _lexical_sources_available(knowledge_base_id):
            raise
        embedding = None
        logger.warning("Embedding initialization failed; using published file search")

    # Determine active collection
    with SessionLocal() as db:
        repo = KnowledgeRepository(db, knowledge_base_id)
        state = repo.get_index_state()
        active_collection = state.active_collection_name
        index_signature = repo.get_index_signature()
        semantic_ready = repo.count_chunks() > 0
        if not semantic_ready:
            from sqlalchemy import select
            from app.models.code_graph import CodeVectorIndexState, EntityVectorIndexState, RelationVectorIndexState
            semantic_ready = any(db.scalar(select(model.id).where(
                model.knowledge_base_id == knowledge_base_id, model.status == "ready",
            ).limit(1)) is not None for model in (CodeVectorIndexState, EntityVectorIndexState, RelationVectorIndexState))

    # The adapter owns connection/path details; runtime only knows a logical index.
    try:
        if embedding is None:
            raise RuntimeError("embedding_unavailable")
        vector_db = providers.vector_store.open(
            embedding=embedding,
            index_ref=index_ref(active_collection, knowledge_base_id, embedding),
        )
    except Exception as exc:
        if _lexical_sources_available(knowledge_base_id):
            vector_db = _UnavailableVectorStore("vector_index_unavailable")
            logger.warning("Vector index unavailable; using published file search (%s)", type(exc).__name__)
        elif isinstance(exc, ValueError) and ("Legacy vector identity is unverified" in str(exc) or "does not match" in str(exc)):
            from rag.errors import IndexCompatibilityError
            raise IndexCompatibilityError(
                "当前索引与模型或解析配置不兼容。请由知识库编辑者在文档管理中执行“重建全库索引”，完成后重试。"
            ) from exc
        else:
            from rag.errors import VectorStoreError
            raise VectorStoreError("知识库向量索引不可用，请检查存储或执行全库重建后重试。", cause=exc) from exc

    # Text retrieval remains the baseline channel. Graph and code retrieval are
    # exposed separately so the workflow can route and explain each channel.
    retriever = create_hybrid_retriever(
        vector_db,
        knowledge_base_id=knowledge_base_id,
    )
    from rag.retrievers.staged_source_retriever import StagedSourceRetriever

    retriever = StagedSourceRetriever(
        knowledge_base_id, kind="text", primary=retriever,
        llm=providers.router_llm or providers.llm,
    )
    graph_retriever = None
    from app.core.config import CODE_GRAPH_ENABLED, KNOWLEDGE_GRAPH_ENABLED
    if KNOWLEDGE_GRAPH_ENABLED:
        from rag.knowledge_graph.retriever import get_graph_retriever

        graph_retriever = get_graph_retriever(knowledge_base_id)
        print("知识图谱检索已启用（独立路由通道）")

    code_retriever = StagedSourceRetriever(
        knowledge_base_id, kind="code", llm=providers.router_llm or providers.llm,
    )
    if CODE_GRAPH_ENABLED:
        from rag.code_graph.retriever import get_code_graph_retriever

        code_retriever = get_code_graph_retriever(
            knowledge_base_id, llm=providers.router_llm or providers.llm,
        )
        if code_retriever is not None:
            print("代码图检索已启用（独立路由通道）")

    runtime = RAGRuntime(
        llm=providers.llm,
        retriever=retriever,
        reranker=providers.reranker,
        knowledge_base_id=knowledge_base_id,
        index_signature=index_signature,
        rewrite_llm=providers.rewrite_llm,
        router_llm=providers.router_llm,
        graph_retriever=graph_retriever,
        code_retriever=code_retriever,
        embedding_model=embedding if semantic_ready else None,
    )

    # Build BM25 index from knowledge_chunks if available
    try:
        from rag.retrievers.bm25_retriever import get_bm25_retriever
        bm25 = get_bm25_retriever(knowledge_base_id)
        bm25.build()
    except Exception as exc:
        logger.warning("BM25 index build skipped: %s", exc)

    print("RAG 初始化完成")
    return runtime


def invalidate_runtime_cache() -> None:
    """清除运行时缓存，下次调用 get_runtime() 时重新初始化。"""
    get_runtime.cache_clear()
    try:
        from rag.retrievers.bm25_retriever import invalidate_bm25

        invalidate_bm25()
    except Exception:
        logger.exception("Failed to invalidate BM25 cache")


def _get_runtime_for_knowledge_base(knowledge_base_id: str) -> RAGRuntime:
    """Keep the default-KB call shape compatible with existing integrations."""
    if knowledge_base_id == DEFAULT_KNOWLEDGE_BASE_ID:
        return get_runtime()
    return get_runtime(knowledge_base_id)


def get_current_runtime(
    knowledge_base_id: str = DEFAULT_KNOWLEDGE_BASE_ID,
) -> RAGRuntime:
    """Refresh cached retrieval dependencies when another process changes the index."""
    runtime = _get_runtime_for_knowledge_base(knowledge_base_id)
    with SessionLocal() as db:
        current_signature = KnowledgeRepository(
            db,
            knowledge_base_id,
        ).get_index_signature()
    if runtime.index_signature == current_signature:
        return runtime

    with _runtime_lock:
        runtime = _get_runtime_for_knowledge_base(knowledge_base_id)
        with SessionLocal() as db:
            current_signature = KnowledgeRepository(
                db,
                knowledge_base_id,
            ).get_index_signature()
        if runtime.index_signature != current_signature:
            invalidate_runtime_cache()
            runtime = _get_runtime_for_knowledge_base(knowledge_base_id)
    return runtime


def get_active_collection_name(
    knowledge_base_id: str = DEFAULT_KNOWLEDGE_BASE_ID,
) -> str | None:
    try:
        with SessionLocal() as db:
            state = KnowledgeRepository(db, knowledge_base_id).get_index_state()
            return state.active_collection_name
    except Exception:
        return None
