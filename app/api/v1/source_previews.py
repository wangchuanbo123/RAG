"""Read bounded, version-checked evidence from published parsed uploads."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.errors import forbidden, not_found
from app.core.database import get_db
from app.models.user import User
from app.repositories.knowledge_base_repository import KnowledgeBaseRepository
from app.services.staged_source_service import StagedSourceService

router = APIRouter(prefix="/knowledge-bases", tags=["source-previews"])


@router.get("/{knowledge_base_id}/source-preview")
def read_source_preview(
    knowledge_base_id: str,
    path: str = Query(min_length=1, max_length=1024),
    input_hash: str = Query(min_length=1, max_length=128),
    revision: str | None = Query(default=None, max_length=512),
    start_line: int = Query(default=1, ge=1, le=1_000_000),
    max_lines: int = Query(default=100, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    repository = KnowledgeBaseRepository(db)
    if not repository.can_read(knowledge_base_id, current_user.id, is_admin=current_user.role == "admin"):
        if repository.get(knowledge_base_id) is None:
            raise not_found("知识库不存在")
        raise forbidden("没有该知识库的访问权限")
    try:
        source = StagedSourceService(db, knowledge_base_id).read(
            path, start_line=start_line, max_lines=max_lines,
        )
        if source.get("input_hash") != input_hash or (revision is not None and source.get("revision") != revision):
            raise ValueError("version_changed")
    except (ValueError, FileNotFoundError, PermissionError):
        raise not_found("该版本的已解析资料不可用，请重新检索以获取当前资料") from None
    return {key: source.get(key) for key in (
        "path", "content", "start_line", "end_line", "revision", "input_hash",
        "current_version_no", "source_state", "verified", "truncated", "page", "document_id",
    )}
