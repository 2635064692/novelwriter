"""Dagster materialize runtime for Graphiti chapter-ingest assets."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy.orm import Session


GRAPHITI_INGEST_FAILED_MESSAGE = "章节入图失败，请稍后重试"


def run_pipeline(
    *,
    novel_id: int,
    session_factory: Callable[[], Session],
    chapter_number: int | None = None,
    instance=None,
    extractor: Any = None,
    episode_writer: Any = None,
    resume: bool = True,
    from_asset: str | None = None,
):
    """Shared execution entry for the graphiti ingest materialize pipeline.

    Returns ``(dagster_run_id, ExecuteInProcessResult)``. Used by the
    background ``build()`` path and the manual rerun POST API.

    *instance* must be a persistent ``DagsterInstance`` (from
    ``get_dagster_instance()``) so runs survive process restarts.
    """
    from dagster import materialize

    resolved_instance = _resolve_dagster_instance(instance)
    all_assets = _all_graphiti_ingest_assets()
    assets_by_key = {asset.key.to_user_string(): asset for asset in all_assets}
    resolved_extractor, resolved_writer = _resolve_graphiti_resources(
        extractor,
        episode_writer,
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

    result = materialize(
        all_assets,
        resources=_materialize_resources(
            session_factory=session_factory,
            novel_id=novel_id,
            chapter_number=chapter_number,
            extractor=resolved_extractor,
            episode_writer=resolved_writer,
            resume_context=resume_context,
        ),
        instance=resolved_instance,
        raise_on_error=False,
        selection=_selected_assets(resume_context, assets_by_key),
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


def _resolve_dagster_instance(instance):
    if instance is not None:
        return instance
    from app.core.dagster_runtime import get_dagster_instance

    return get_dagster_instance()


def _resolve_graphiti_resources(extractor: Any, episode_writer: Any) -> tuple[Any, Any]:
    from dagster_pipeline.graphiti_resources import (
        LiveGraphitiEpisodeWriter,
        LiveGraphitiExtractor,
    )

    return extractor or LiveGraphitiExtractor(), episode_writer or LiveGraphitiEpisodeWriter()


def _materialize_resources(
    *,
    session_factory: Callable[[], Session],
    novel_id: int,
    chapter_number: int | None,
    extractor: Any,
    episode_writer: Any,
    resume_context: dict[str, Any] | None,
) -> dict[str, Any]:
    from dagster import ResourceDefinition

    chapter_source = _chapter_source(
        novel_id=novel_id,
        chapter_number=chapter_number,
        session_factory=session_factory,
    )
    return {
        "graphiti_chapter_source": _hardcoded_chapter_source_resource(
            ResourceDefinition,
            chapter_source,
        ),
        "graphiti_extractor": extractor,
        "graphiti_episode_writer": episode_writer,
        "io_manager": _build_graphiti_io_manager(
            session_factory=session_factory,
            novel_id=novel_id,
            chapter_number=chapter_number,
            resume_context=resume_context,
        ),
    }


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

    db = session_factory()
    try:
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
        "plan": CheckpointPlanner.plan(
            completed_assets=completed,
            from_asset=from_asset,
        ),
    }


def _build_graphiti_io_manager(
    *,
    session_factory: Callable[[], Session],
    novel_id: int,
    chapter_number: int | None,
    resume_context: dict[str, Any] | None,
):
    from dagster import IOManagerDefinition
    from dagster_pipeline.io_managers import GraphitiDBIOManager
    from dagster_pipeline.resources import InMemoryIOManager

    if resume_context is None or chapter_number is None:
        InMemoryIOManager.store = {}
        return InMemoryIOManager(store={})

    manager = GraphitiDBIOManager(
        session_factory=session_factory,
        novel_id=novel_id,
        chapter_number=chapter_number,
        input_fingerprint=resume_context["fingerprint"],
    )
    return IOManagerDefinition.hardcoded_io_manager(manager)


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

