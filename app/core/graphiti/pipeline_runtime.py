"""Direct named-job execution helper for Graphiti chapter ingestion."""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.dagster_runtime import build_dagster_run_tags
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI


def run_pipeline(
    *,
    novel_id: int,
    session_factory: Callable[[], Session],
    chapter_number: int | None = None,
    instance=None,
    extractor: Any = None,
    episode_writer: Any = None,
    chapter_summarizer: Any = None,
    chapter_summary_store: Any = None,
):
    """Execute the complete named Graphiti job without legacy resume planning."""
    resolved_instance = _resolve_dagster_instance(instance)
    execution_context = _execution_context(
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
    )
    (
        resolved_extractor,
        resolved_writer,
        resolved_summarizer,
        resolved_summary_store,
    ) = _resolve_graphiti_resources(
        extractor,
        episode_writer,
        session_factory,
        chapter_summarizer,
        chapter_summary_store,
    )
    resources = _materialize_resources(
        session_factory=session_factory,
        novel_id=novel_id,
        chapter_number=chapter_number,
        extractor=resolved_extractor,
        episode_writer=resolved_writer,
        chapter_summarizer=resolved_summarizer,
        chapter_summary_store=resolved_summary_store,
        execution_context=execution_context,
    )
    result = _execute_graphiti_job(
        resources=resources,
        instance=resolved_instance,
        novel_id=novel_id,
        chapter_number=chapter_number,
        execution_context=execution_context,
    )
    return result.run_id, result


def _execute_graphiti_job(
    *,
    resources: dict[str, Any],
    instance: Any,
    novel_id: int,
    chapter_number: int | None,
    execution_context: dict[str, str] | None,
):
    from dagster import Definitions
    from dagster_pipeline.graphiti_jobs import graphiti_ingest_job
    from dagster_pipeline.graphiti_partitions import GRAPHITI_PARTITIONS_NAME

    tags = build_dagster_run_tags(
        workflow_key="graphiti_ingest",
        novel_id=novel_id,
        chapter_number=chapter_number,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
    )
    partition_key = None
    if execution_context is not None:
        partition_key = execution_context["partition_key"]
        instance.add_dynamic_partitions(GRAPHITI_PARTITIONS_NAME, [partition_key])
        tags["dagster/partition"] = partition_key
        tags["graphiti/source_trigger_version"] = execution_context["data_version"]

    definitions = Definitions(
        assets=_all_graphiti_ingest_assets(),
        jobs=[graphiti_ingest_job],
        resources=resources,
    )
    return definitions.resolve_job_def("graphiti_ingest_job").execute_in_process(
        instance=instance,
        partition_key=partition_key,
        raise_on_error=False,
        tags=tags,
    )


def _resolve_dagster_instance(instance):
    if instance is not None:
        return instance
    from app.core.dagster_runtime import get_dagster_instance

    return get_dagster_instance()


def _execution_context(
    *,
    novel_id: int,
    chapter_number: int | None,
    session_factory: Callable[[], Session],
) -> dict[str, str] | None:
    if chapter_number is None:
        return None
    from app.core.graphiti.change_events import source_trigger_version_for_chapter
    from app.models import Chapter
    from dagster_pipeline.graphiti_partitions import encode_graphiti_partition_key

    db = session_factory()
    try:
        chapter = (
            db.query(Chapter)
            .filter(
                Chapter.novel_id == novel_id,
                Chapter.chapter_number == chapter_number,
            )
            .one()
        )
        data_version = source_trigger_version_for_chapter(chapter)
    finally:
        db.close()
    return {
        "partition_key": encode_graphiti_partition_key(novel_id, chapter_number),
        "data_version": data_version,
    }


def _resolve_graphiti_resources(
    extractor: Any,
    episode_writer: Any,
    session_factory: Callable[[], Session],
    chapter_summarizer: Any,
    chapter_summary_store: Any,
) -> tuple[Any, Any, Any, Any]:
    from dagster_pipeline.graphiti_resources import (
        LiveGraphitiEpisodeWriter,
        LiveGraphitiExtractor,
        make_session_factory,
    )
    from dagster_pipeline.graphiti_summary_resources import (
        InMemoryGraphitiChapterSummarizer,
        LiveGraphitiChapterSummarizer,
        SessionFactoryGraphitiChapterSummaryStore,
    )

    store = chapter_summary_store or SessionFactoryGraphitiChapterSummaryStore()
    if hasattr(store, "_session_factory"):
        store._session_factory = make_session_factory(_resolve_engine(session_factory))
    summarizer = chapter_summarizer
    if summarizer is None:
        summarizer = (
            InMemoryGraphitiChapterSummarizer()
            if (extractor is not None or episode_writer is not None)
            else LiveGraphitiChapterSummarizer()
        )
    return (
        extractor or LiveGraphitiExtractor(),
        episode_writer or LiveGraphitiEpisodeWriter(),
        summarizer,
        store,
    )


def _materialize_resources(
    *,
    session_factory: Callable[[], Session],
    novel_id: int,
    chapter_number: int | None,
    extractor: Any,
    episode_writer: Any,
    chapter_summarizer: Any,
    chapter_summary_store: Any,
    execution_context: dict[str, str] | None,
) -> dict[str, Any]:
    from dagster import ResourceDefinition
    from dagster_pipeline.io_managers import build_graphiti_io_manager
    from dagster_pipeline.resources import bind_io_manager

    chapter_source = _chapter_source(
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
    )
    resources = {
        "graphiti_chapter_source": _hardcoded_chapter_source_resource(
            ResourceDefinition,
            chapter_source,
        ),
        "graphiti_chapter_summarizer": chapter_summarizer,
        "graphiti_chapter_summary_store": ResourceDefinition.hardcoded_resource(
            chapter_summary_store
        ),
        "graphiti_extractor": extractor,
        "graphiti_episode_writer": episode_writer,
    }
    return bind_io_manager(
        resources,
        io_manager=build_graphiti_io_manager(
            session_factory=session_factory,
            novel_id=novel_id,
            chapter_number=chapter_number,
            execution_context=execution_context,
        ),
    )


def _chapter_source(
    *,
    novel_id: int,
    chapter_number: int | None,
    session_factory: Callable[[], Session],
):
    from dagster_pipeline.graphiti_resources import (
        SessionFactoryGraphitiChapterSource,
        make_session_factory,
    )

    source = SessionFactoryGraphitiChapterSource(
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    source._session_factory = make_session_factory(_resolve_engine(session_factory))
    return source


def _hardcoded_chapter_source_resource(resource_definition_cls, chapter_source: Any):
    resource = resource_definition_cls.hardcoded_resource(chapter_source)
    resource.chapter_number = chapter_source.chapter_number
    resource.novel_id = chapter_source.novel_id
    return resource


def _resolve_engine(session_factory: Callable[[], Session]):
    db = session_factory()
    try:
        engine = db.get_bind()
        return getattr(engine, "engine", engine)
    finally:
        db.close()


def _all_graphiti_ingest_assets():
    from dagster_pipeline.graphiti_assets import (
        chapter_graph_payload,
        chapter_summary_payload,
        graphiti_episode_requests,
        graphiti_ingest_result,
        graphiti_ingest_status,
        graphiti_source_chapters,
    )

    return [
        graphiti_source_chapters,
        chapter_summary_payload,
        graphiti_episode_requests,
        chapter_graph_payload,
        graphiti_ingest_result,
        graphiti_ingest_status,
    ]


__all__ = ["run_pipeline"]
