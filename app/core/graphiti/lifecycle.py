"""Graphiti 运行时生命周期：lazy 单例 + group_id 映射 + lifespan init/close
+ DerivedAssetJobAdapter（入图编排接入运行时）。

单例策略：保持同步 adapter 简单，避免把 app.state/settings 透传进固定签名的
DerivedAssetJobAdapter Protocol。graphiti_enabled=False 时 get_graphiti_service
抛异常（强依赖 Neo4j，不降级）。

Adapter 的 build() 调 dagster.materialize 跑入图资产链；dagster resource 的
setup_for_execution 自建 event loop 处理 async，故 build() 不需 asyncio.run。
build() 跑在 BackgroundTasks 线程池线程（无 event loop），dagster materialize 安全。
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.derived_assets import (
    DERIVED_ASSET_KIND_GRAPHITI,
    DerivedAssetPersistResult,
    enqueue_derived_asset_job,
    run_derived_asset_job_until_idle,
)
from app.core.graphiti.service import GraphitiService, GraphitiServiceError
from app.models import Chapter, DerivedAssetJob, Novel

logger = logging.getLogger(__name__)

_graphiti_service: GraphitiService | None = None
_lock = threading.Lock()

GRAPH_STATUS_MISSING = "missing"
GRAPH_STATUS_STALE = "stale"
GRAPH_STATUS_FRESH = "fresh"
GRAPH_STATUS_FAILED = "failed"
GRAPHITI_INGEST_FAILED_MESSAGE = "章节入图失败，请稍后重试"


def graph_group_id(novel_id: int) -> str:
    """Graphiti 图分区标识（R11）。前缀 novel_ 防与其他 group 冲突。"""
    return f"novel_{int(novel_id)}"


def get_graphiti_service() -> GraphitiService:
    """返回 GraphitiService 单例。graphiti_enabled=False 时抛 GraphitiServiceError。"""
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
    """lifespan 启动时调用：best-effort 初始化单例连接。"""
    settings = get_settings()
    if not settings.graphiti_enabled:
        logger.info("Graphiti 未启用，跳过初始化")
        return
    svc = get_graphiti_service()
    if svc._graphiti is None:
        await svc.initialize()
        logger.info("Graphiti 服务已初始化")


async def close_graphiti_service() -> None:
    """lifespan 关闭时调用：释放单例连接。"""
    global _graphiti_service
    if _graphiti_service is not None:
        try:
            await _graphiti_service.close()
        except Exception:
            logger.exception("关闭 Graphiti 服务时出错")
        finally:
            _graphiti_service = None


# ---------------------------------------------------------------------------
# Per-chapter graph state helpers (Chapter.graph_ready/graph_status source of truth)
# ---------------------------------------------------------------------------


def mark_chapter_graph_stale(db: Session, *, novel_id: int, chapter_number: int) -> None:
    """Invalidate a chapter's graph state (called on chapter text update)."""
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
    """Bump per-novel graph_revision counter; returns the new target revision."""
    new_revision = max(int(getattr(novel, "graph_revision", 0) or 0), 0) + 1
    novel.graph_revision = new_revision
    return new_revision


# ---------------------------------------------------------------------------
# GraphitiJobAdapter — sync adapter bridging dagster materialize
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class GraphitiBuildOutput:
    asset_state: str
    ingested: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)
    dagster_run_id: str | None = None


class _GraphitiJobAdapter:
    """DerivedAssetJobAdapter for Graphiti chapter ingestion (asset_kind=graphiti)."""

    asset_kind = DERIVED_ASSET_KIND_GRAPHITI

    def build(
        self,
        *,
        novel_id: int,
        target_revision: int,
        session_factory: Callable[[], Session],
        settings: Settings,
        chapter_number: int | None = None,
    ) -> GraphitiBuildOutput:
        db = session_factory()
        try:
            query = (
                db.query(Chapter.chapter_number)
                .filter(
                    Chapter.novel_id == novel_id,
                    Chapter.graph_status.in_(
                        (GRAPH_STATUS_MISSING, GRAPH_STATUS_STALE, GRAPH_STATUS_FAILED)
                    ),
                )
                .order_by(Chapter.chapter_number.asc())
            )
            if chapter_number is not None:
                query = query.filter(Chapter.chapter_number == chapter_number)
            pending = query.all()
            pending_numbers = [int(row[0]) for row in pending]
        finally:
            db.close()

        if not pending_numbers:
            return GraphitiBuildOutput(asset_state=GRAPH_STATUS_FRESH)

        from app.core.dagster_runtime import get_dagster_instance

        run_id, result = run_pipeline(
            novel_id=novel_id,
            session_factory=session_factory,
            chapter_number=chapter_number,
            instance=get_dagster_instance(),
        )
        ingested: list[int] = []
        failed: list[int] = []
        if result.success:
            status_node = result.output_for_node("graphiti_ingest_result")
            ingested = [int(e["chapter_number"]) for e in (status_node.get("ingested") or [])]
            failed = [int(e["chapter_number"]) for e in (status_node.get("skipped") or [])]
        else:
            failed = list(pending_numbers)
        return GraphitiBuildOutput(
            asset_state=GRAPH_STATUS_FRESH if not failed else GRAPH_STATUS_FAILED,
            ingested=ingested,
            failed=failed,
            dagster_run_id=run_id,
        )

    def persist_success(
        self,
        *,
        db: Session,
        job: DerivedAssetJob,
        target_revision: int,
        build_output: GraphitiBuildOutput,
    ) -> DerivedAssetPersistResult:
        if build_output.ingested:
            db.query(Chapter).filter(
                Chapter.novel_id == job.novel_id,
                Chapter.chapter_number.in_(build_output.ingested),
            ).update(
                {
                    Chapter.graph_ready: True,
                    Chapter.graph_status: GRAPH_STATUS_FRESH,
                    Chapter.graph_error: None,
                },
                synchronize_session=False,
            )
        if build_output.failed:
            db.query(Chapter).filter(
                Chapter.novel_id == job.novel_id,
                Chapter.chapter_number.in_(build_output.failed),
            ).update(
                {
                    Chapter.graph_ready: False,
                    Chapter.graph_status: GRAPH_STATUS_FAILED,
                    Chapter.graph_error: GRAPHITI_INGEST_FAILED_MESSAGE,
                },
                synchronize_session=False,
            )
        if build_output.dagster_run_id:
            job.dagster_run_id = build_output.dagster_run_id
        return DerivedAssetPersistResult(
            completed_revision=target_revision,
            result={"ingested": build_output.ingested, "failed": build_output.failed},
            superseded=bool(build_output.failed),
        )

    def persist_failure(
        self,
        *,
        db: Session,
        job: DerivedAssetJob,
        target_revision: int,
        error: str,
    ) -> bool:
        db.query(Chapter).filter(
            Chapter.novel_id == job.novel_id,
            Chapter.graph_status.in_((GRAPH_STATUS_MISSING, GRAPH_STATUS_STALE)),
        ).update(
            {
                Chapter.graph_ready: False,
                Chapter.graph_status: GRAPH_STATUS_FAILED,
                Chapter.graph_error: error,
            },
            synchronize_session=False,
        )
        return False

    def sanitize_error(self, exc: Exception) -> str:
        _ = exc
        return GRAPHITI_INGEST_FAILED_MESSAGE


def run_pipeline(
    *,
    novel_id: int,
    session_factory: Callable[[], Session],
    chapter_number: int | None = None,
    instance=None,
    extractor: Any = None,
    episode_writer: Any = None,
):
    """Shared execution entry for the graphiti ingest materialize pipeline.

    Returns ``(dagster_run_id, ExecuteInProcessResult)``. Used by the
    background ``build()`` path and the manual rerun POST API.

    *instance* must be a persistent ``DagsterInstance`` (from
    ``get_dagster_instance()``) so runs survive process restarts.
    """
    from dagster import DagsterInstance, ResourceDefinition, materialize

    from dagster_pipeline.graphiti_assets import (
        chapter_graph_payload,
        graphiti_episode_requests,
        graphiti_ingest_result,
        graphiti_ingest_status,
        graphiti_source_chapters,
    )
    from dagster_pipeline.graphiti_resources import (
        LiveGraphitiEpisodeWriter,
        LiveGraphitiExtractor,
        SessionFactoryGraphitiChapterSource,
        make_session_factory,
    )
    from dagster_pipeline.resources import InMemoryIOManager

    resolved_instance = instance
    if resolved_instance is None:
        from app.core.dagster_runtime import get_dagster_instance

        resolved_instance = get_dagster_instance()

    # build a session_factory bound to the app engine for the chapter source
    db_for_source = session_factory()
    try:
        engine = db_for_source.get_bind()
        engine = getattr(engine, "engine", engine)
    finally:
        db_for_source.close()

    chapter_source = SessionFactoryGraphitiChapterSource(
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    chapter_source._session_factory = make_session_factory(engine)
    InMemoryIOManager.store = {}
    result = materialize(
        [
            graphiti_source_chapters,
            graphiti_episode_requests,
            chapter_graph_payload,
            graphiti_ingest_result,
            graphiti_ingest_status,
        ],
        resources={
            "graphiti_chapter_source": ResourceDefinition.hardcoded_resource(chapter_source),
            "graphiti_extractor": extractor or LiveGraphitiExtractor(),
            "graphiti_episode_writer": episode_writer or LiveGraphitiEpisodeWriter(),
            "io_manager": InMemoryIOManager(store={}),
        },
        instance=resolved_instance,
        raise_on_error=False,
    )
    return result.run_id, result


def _all_graphiti_ingest_assets():
    """Resolve the 5 ingest-chain assets for materialize selection."""
    from dagster_pipeline.graphiti_assets import (
        chapter_graph_payload,
        graphiti_episode_requests,
        graphiti_ingest_result,
        graphiti_ingest_status,
        graphiti_source_chapters,
    )

    return [
        graphiti_source_chapters,
        graphiti_episode_requests,
        chapter_graph_payload,
        graphiti_ingest_result,
        graphiti_ingest_status,
    ]


GRAPHITI_JOB_ADAPTER = _GraphitiJobAdapter()


def enqueue_graphiti_ingest(
    db: Session,
    *,
    novel_id: int,
    target_revision: int,
    settings: Settings | None = None,
    chapter_number: int | None = None,
):
    return enqueue_derived_asset_job(
        db,
        novel_id=novel_id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        target_revision=target_revision,
        settings=settings,
        chapter_number=chapter_number,
    )


def run_graphiti_ingest_for_pending(
    novel_id: int,
    *,
    session_factory: Callable[[], Session],
    settings: Settings | None = None,
    chapter_number: int | None = None,
) -> None:
    """Run the graphiti ingest job until idle. Called from a BackgroundTasks
    threadpool thread (no event loop) — dagster materialize is safe here."""
    resolved_settings = settings or get_settings()
    db = session_factory()
    try:
        novel = db.query(Novel).filter(Novel.id == novel_id).first()
        if novel is None:
            return
        target = mark_novel_graph_inputs_changed(novel)
        enqueue_graphiti_ingest(
            db,
            novel_id=novel_id,
            target_revision=target,
            settings=resolved_settings,
            chapter_number=chapter_number,
        )
        db.commit()
    finally:
        db.close()

    run_derived_asset_job_until_idle(
        novel_id=novel_id,
        adapter=GRAPHITI_JOB_ADAPTER,
        session_factory=session_factory,
        settings=resolved_settings,
        chapter_number=chapter_number,
    )
