"""Graphiti service lifecycle and per-chapter graph state helpers."""

from __future__ import annotations

import logging
import threading

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.graphiti.service import GraphitiService, GraphitiServiceError
from app.models import Chapter, Novel

logger = logging.getLogger(__name__)

_graphiti_service: GraphitiService | None = None
_lock = threading.Lock()

GRAPH_STATUS_MISSING = "missing"
GRAPH_STATUS_STALE = "stale"
GRAPH_STATUS_FRESH = "fresh"
GRAPH_STATUS_FAILED = "failed"
GRAPHITI_INGEST_FAILED_MESSAGE = "章节入图失败，请稍后重试"


def graph_group_id(novel_id: int) -> str:
    return f"novel_{int(novel_id)}"


def get_graphiti_service() -> GraphitiService:
    settings = get_settings()
    if not settings.graphiti_enabled:
        raise GraphitiServiceError("graphiti 未启用（graphiti_enabled=False）")
    global _graphiti_service
    if _graphiti_service is None:
        with _lock:
            if _graphiti_service is None:
                _graphiti_service = GraphitiService()
    return _graphiti_service


async def init_graphiti_service() -> None:
    if not get_settings().graphiti_enabled:
        logger.info("Graphiti 未启用，跳过初始化")
        return
    service = get_graphiti_service()
    if service._graphiti is None:
        await service.initialize()
        logger.info("Graphiti 服务已初始化")


async def close_graphiti_service() -> None:
    global _graphiti_service
    if _graphiti_service is None:
        return
    try:
        await _graphiti_service.close()
    except Exception:
        logger.exception("关闭 Graphiti 服务时出错")
    finally:
        _graphiti_service = None


def mark_chapter_graph_stale(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
) -> None:
    """Invalidate the legacy chapter display fields without checkpoint writes."""
    db.query(Chapter).filter(
        Chapter.novel_id == novel_id,
        Chapter.chapter_number == chapter_number,
    ).update(
        {
            Chapter.graph_ready: False,
            Chapter.graph_status: GRAPH_STATUS_STALE,
            Chapter.graph_error: None,
        },
        synchronize_session=False,
    )


def mark_novel_graph_inputs_changed(novel: Novel) -> int:
    new_revision = max(int(getattr(novel, "graph_revision", 0) or 0), 0) + 1
    novel.graph_revision = new_revision
    return new_revision


__all__ = [
    "GRAPHITI_INGEST_FAILED_MESSAGE",
    "GRAPH_STATUS_FAILED",
    "GRAPH_STATUS_FRESH",
    "GRAPH_STATUS_MISSING",
    "GRAPH_STATUS_STALE",
    "close_graphiti_service",
    "get_graphiti_service",
    "graph_group_id",
    "init_graphiti_service",
    "mark_chapter_graph_stale",
    "mark_novel_graph_inputs_changed",
]
