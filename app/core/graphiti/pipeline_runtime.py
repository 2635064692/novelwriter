"""Dagster materialize runtime for Graphiti chapter-ingest assets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.dagster_runtime import build_dagster_run_tags
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI


GRAPHITI_INGEST_FAILED_MESSAGE = "章节入图失败，请稍后重试"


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
    resume: bool = True,
    from_asset: str | None = None,
):
    """Shared execution entry for the graphiti ingest materialize pipeline.

    Returns ``(dagster_run_id, ExecuteInProcessResult)``. Used by the
    background ``build()`` path and the manual rerun POST API.

    *instance* must be a persistent ``DagsterInstance`` (from
    ``get_dagster_instance()``) so runs survive process restarts.
    """
    resolved_instance = _resolve_dagster_instance(instance)
    all_assets = _all_graphiti_ingest_assets()
    assets_by_key = {asset.key.to_user_string(): asset for asset in all_assets}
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
    resume_context = _plan_resume_context(
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
        extractor=resolved_extractor,
        resume=resume,
        from_asset=from_asset,
    )
    if resume_context is not None and resume_context["plan"].is_cache_hit:
        return _cached_resume_result(session_factory, novel_id, chapter_number, resume_context)

    resources = _materialize_resources(
        session_factory=session_factory,
        novel_id=novel_id,
        chapter_number=chapter_number,
        extractor=resolved_extractor,
        episode_writer=resolved_writer,
        chapter_summarizer=resolved_summarizer,
        chapter_summary_store=resolved_summary_store,
        resume_context=resume_context,
    )
    result = _execute_graphiti_job(
        all_assets=all_assets,
        assets_by_key=assets_by_key,
        resources=resources,
        instance=resolved_instance,
        novel_id=novel_id,
        chapter_number=chapter_number,
        resume_context=resume_context,
    )
    _record_resume_failure_if_needed(
        result=result,
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
        resume_context=resume_context,
    )
    _attach_resume_metadata(result, resume_context)
    return result.run_id, result


def _execute_graphiti_job(
    *,
    all_assets: list[Any],
    assets_by_key: dict[str, Any],
    resources: dict[str, Any],
    instance: Any,
    novel_id: int,
    chapter_number: int | None,
    resume_context: dict[str, Any] | None,
):
    from dagster import Definitions
    from dagster_pipeline.graphiti_jobs import graphiti_ingest_job
    from dagster_pipeline.graphiti_partitions import (
        GRAPHITI_PARTITIONS_NAME,
        encode_graphiti_partition_key,
    )

    tags = build_dagster_run_tags(
        workflow_key="graphiti_ingest",
        novel_id=novel_id,
        chapter_number=chapter_number,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
    )
    partition_key = None
    if chapter_number is not None:
        partition_key = encode_graphiti_partition_key(novel_id, chapter_number)
        instance.add_dynamic_partitions(GRAPHITI_PARTITIONS_NAME, [partition_key])
        tags["dagster/partition"] = partition_key
    if resume_context is not None and resume_context.get("data_version"):
        tags["graphiti/source_trigger_version"] = resume_context["data_version"]

    defs = Definitions(
        assets=all_assets,
        jobs=[graphiti_ingest_job],
        resources=resources,
    )
    job_def = defs.resolve_job_def("graphiti_ingest_job")
    selection = _selected_assets(resume_context, assets_by_key)
    return job_def.execute_in_process(
        instance=instance,
        partition_key=partition_key,
        asset_selection=[asset.key for asset in selection] if selection else None,
        raise_on_error=False,
        tags=tags,
    )


def _resolve_dagster_instance(instance):
    if instance is not None:
        return instance
    from app.core.dagster_runtime import get_dagster_instance

    return get_dagster_instance()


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
    resume_context: dict[str, Any] | None,
) -> dict[str, Any]:
    from dagster import ResourceDefinition
    from dagster_pipeline.io_managers import build_graphiti_io_manager
    from dagster_pipeline.resources import bind_io_manager

    chapter_source = _chapter_source(
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
    )
    return bind_io_manager({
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
    }, io_manager=build_graphiti_io_manager(
            session_factory=session_factory,
            novel_id=novel_id,
            chapter_number=chapter_number,
            resume_context=resume_context,
        ))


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

    chapter_source = SessionFactoryGraphitiChapterSource(
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    chapter_source._session_factory = make_session_factory(_resolve_engine(session_factory))
    return chapter_source


def _hardcoded_chapter_source_resource(resource_definition_cls, chapter_source: Any):
    resource = resource_definition_cls.hardcoded_resource(chapter_source)
    # Existing unit tests inspect the resource object passed to materialize.
    # Keeping these attributes on the wrapper preserves that lightweight
    # contract while still using hardcoded_resource for real Dagster execution.
    resource.chapter_number = chapter_source.chapter_number
    resource.novel_id = chapter_source.novel_id
    return resource


def _resolve_engine(session_factory: Callable[[], Session]):
    db_for_source = session_factory()
    try:
        engine = db_for_source.get_bind()
        return getattr(engine, "engine", engine)
    finally:
        db_for_source.close()


def _plan_resume_context(
    *,
    novel_id: int,
    chapter_number: int | None,
    session_factory: Callable[[], Session],
    extractor: Any,
    resume: bool,
    from_asset: str | None,
) -> dict[str, Any] | None:
    if not resume or chapter_number is None:
        return None

    from app.core.graphiti.checkpoints import (
        CheckpointPlanner,
        completed_graphiti_assets,
        graphiti_source_fingerprint,
    )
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
        fingerprint = graphiti_source_fingerprint(
            db,
            novel_id=novel_id,
            chapter_number=chapter_number,
            model_name=extractor.model_name(),
        )
        completed = completed_graphiti_assets(
            db,
            novel_id=novel_id,
            chapter_number=chapter_number,
            input_fingerprint=fingerprint,
        )
    finally:
        db.close()

    return {
        "fingerprint": fingerprint,
        "partition_key": encode_graphiti_partition_key(novel_id, chapter_number),
        "data_version": data_version,
        "plan": CheckpointPlanner.plan(
            completed_assets=completed,
            from_asset=from_asset,
        ),
    }


def _selected_assets(
    resume_context: dict[str, Any] | None,
    assets_by_key: dict[str, Any],
) -> list[Any] | None:
    if resume_context is None:
        return None
    return [assets_by_key[key] for key in resume_context["plan"].selected_asset_keys]


@dataclass(slots=True)
class _CachedGraphitiPipelineResult:
    run_id: str | None
    outputs: dict[str, Any]
    success: bool = True

    def output_for_node(self, node_name: str) -> Any:
        return self.outputs[node_name]

    def is_node_untouched(self, _node_name: str) -> bool:
        return True


def _cached_resume_result(
    session_factory: Callable[[], Session],
    novel_id: int,
    chapter_number: int | None,
    resume_context: dict[str, Any],
) -> tuple[str | None, _CachedGraphitiPipelineResult]:
    from app.core.graphiti.checkpoints import (
        GRAPHITI_INGEST_RESULT,
        GRAPHITI_INGEST_STATUS,
    )
    from dagster_pipeline.io_managers import load_graphiti_output

    if chapter_number is None:
        return None, _CachedGraphitiPipelineResult(run_id=None, outputs={})
    outputs = {
        key: load_graphiti_output(
            session_factory,
            novel_id=novel_id,
            chapter_number=chapter_number,
            asset_key=key,
            input_fingerprint=resume_context["fingerprint"],
            partition_key=resume_context.get("partition_key"),
            data_version=resume_context.get("data_version"),
        )
        for key in (GRAPHITI_INGEST_RESULT, GRAPHITI_INGEST_STATUS)
    }
    result = _CachedGraphitiPipelineResult(run_id=None, outputs=outputs)
    _attach_resume_metadata(result, resume_context)
    return None, result


def _record_resume_failure_if_needed(
    *,
    result: Any,
    novel_id: int,
    chapter_number: int | None,
    session_factory: Callable[[], Session],
    resume_context: dict[str, Any] | None,
) -> None:
    if result.success or resume_context is None or chapter_number is None:
        return

    from app.core.graphiti.checkpoints import (
        completed_graphiti_assets,
        mark_graphiti_checkpoint_failed,
    )

    db = session_factory()
    try:
        completed = completed_graphiti_assets(
            db,
            novel_id=novel_id,
            chapter_number=chapter_number,
            input_fingerprint=resume_context["fingerprint"],
        )
        failed_key = next(
            (
                key for key in resume_context["plan"].selected_asset_keys
                if key not in completed
            ),
            None,
        )
        if failed_key is not None:
            mark_graphiti_checkpoint_failed(
                db,
                novel_id=novel_id,
                chapter_number=chapter_number,
                asset_key=failed_key,
                input_fingerprint=resume_context["fingerprint"],
                dagster_run_id=getattr(result, "run_id", None),
                error=GRAPHITI_INGEST_FAILED_MESSAGE,
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _attach_resume_metadata(result: Any, resume_context: dict[str, Any] | None) -> None:
    if resume_context is None:
        return
    plan = resume_context["plan"]
    setattr(result, "resume_from_asset", plan.resume_from_asset)
    setattr(result, "skipped_asset_keys", list(plan.skipped_asset_keys))


def _all_graphiti_ingest_assets():
    """Resolve the ingest-chain assets for materialize selection."""
    from dagster_pipeline.graphiti_assets import (
        chapter_summary_payload,
        chapter_graph_payload,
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
