"""Native Graphiti asset-state projection.

Dagster owns execution state. The application database owns the current source
identity and durable payload address. This module combines those sources.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.change_events import source_trigger_version_for_chapter
from app.core.graphiti.output_protocol import GRAPHITI_INGEST_ASSET_KEYS
from app.models import Chapter, GraphitiChangeEvent, PipelineAssetOutput
from dagster_pipeline.graphiti_partitions import encode_graphiti_partition_key


_ACTIVE_RUN_STATUSES = {"QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING"}
_FAILED_RUN_STATUSES = {"FAILURE", "CANCELED"}


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _latest_event(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
) -> GraphitiChangeEvent | None:
    return (
        db.query(GraphitiChangeEvent)
        .filter(
            GraphitiChangeEvent.novel_id == novel_id,
            GraphitiChangeEvent.chapter_number == chapter_number,
        )
        .order_by(desc(GraphitiChangeEvent.event_id))
        .first()
    )


def _latest_outputs(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    current_version: str | None,
) -> dict[str, PipelineAssetOutput]:
    rows = (
        db.query(PipelineAssetOutput)
        .filter(
            PipelineAssetOutput.novel_id == novel_id,
            PipelineAssetOutput.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetOutput.chapter_number == chapter_number,
        )
        .order_by(
            PipelineAssetOutput.dagster_asset_key,
            desc(PipelineAssetOutput.created_at),
            desc(PipelineAssetOutput.id),
        )
        .all()
    )
    latest: dict[str, PipelineAssetOutput] = {}
    for row in rows:
        selected = latest.get(row.dagster_asset_key)
        if selected is None or (
            current_version
            and row.data_version == current_version
            and selected.data_version != current_version
        ):
            latest[row.dagster_asset_key] = row
    return latest


def _run_status(record: Any) -> str:
    dagster_run = getattr(record, "dagster_run", record)
    status = getattr(dagster_run, "status", "")
    return str(getattr(status, "value", status)).upper()


def _matching_run_status(
    instance: Any,
    *,
    novel_id: int,
    chapter_number: int,
    source_trigger_version: str | None,
) -> tuple[str | None, str | None]:
    if instance is None:
        return None, None
    try:
        records = instance.get_run_records(limit=200, ascending=False)
    except Exception:
        return None, None
    for record in records:
        run = getattr(record, "dagster_run", record)
        tags = dict(getattr(run, "tags", {}) or {})
        if tags.get("novwr/workflow") != "graphiti_ingest":
            continue
        if tags.get("novwr/asset_kind") != DERIVED_ASSET_KIND_GRAPHITI:
            continue
        if tags.get("novwr/novel_id") != str(novel_id):
            continue
        if tags.get("novwr/chapter_number") != str(chapter_number):
            continue
        if source_trigger_version and (
            tags.get("graphiti/source_trigger_version") != source_trigger_version
        ):
            continue
        return _run_status(record), getattr(run, "run_id", None)
    return None, None


def _execution_status(run_status: str | None) -> str | None:
    if run_status in _ACTIVE_RUN_STATUSES:
        return "running" if run_status in {"STARTED", "CANCELING"} else "queued"
    if run_status in _FAILED_RUN_STATUSES:
        return "failed"
    return None


def _freshness(
    output: PipelineAssetOutput | None,
    *,
    settings: Settings,
) -> dict[str, Any]:
    max_lag_seconds = max(int(settings.graphiti_freshness_max_lag_minutes), 1) * 60
    if output is None or output.created_at is None:
        return {
            "status": "unknown",
            "age_seconds": None,
            "max_lag_seconds": max_lag_seconds,
        }
    created_at = output.created_at
    if created_at.tzinfo is not None:
        created_at = created_at.astimezone(timezone.utc).replace(tzinfo=None)
    age_seconds = max((_utcnow_naive() - created_at).total_seconds(), 0)
    return {
        "status": "fresh" if age_seconds <= max_lag_seconds else "stale",
        "age_seconds": round(age_seconds, 3),
        "max_lag_seconds": max_lag_seconds,
    }


def graphiti_native_state_summary(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    instance: Any = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Project checkpoint-compatible state without reading checkpoint rows."""

    resolved_settings = settings or get_settings()
    chapter = (
        db.query(Chapter)
        .filter(
            Chapter.novel_id == novel_id,
            Chapter.chapter_number == chapter_number,
        )
        .first()
    )
    latest_event = _latest_event(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    current_version = (
        source_trigger_version_for_chapter(chapter)
        if chapter is not None
        else getattr(latest_event, "source_trigger_version", None)
    )
    deleted = chapter is None and getattr(latest_event, "operation", None) == "delete"
    outputs = _latest_outputs(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
        current_version=current_version,
    )
    run_status, run_id = _matching_run_status(
        instance,
        novel_id=novel_id,
        chapter_number=chapter_number,
        source_trigger_version=current_version,
    )
    active_status = _execution_status(run_status)
    partition_key = encode_graphiti_partition_key(novel_id, chapter_number)

    checkpoints: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    failed_run = run_status in _FAILED_RUN_STATUSES
    failure_assigned = False
    # At most one frontier asset is active/failed while a run is in flight or failed.
    # Assets that already wrote a current-version output stay completed (not "all running").
    active_frontier_assigned = False
    for asset_key in GRAPHITI_INGEST_ASSET_KEYS:
        output = outputs.get(asset_key)
        has_current_output = output is not None and (
            not current_version or output.data_version == current_version
        )
        if deleted:
            status = "deleted"
        elif has_current_output:
            status = "completed"
        elif active_status in {"queued", "running"} and not active_frontier_assigned:
            status = active_status
            active_frontier_assigned = True
        elif failed_run and not failure_assigned:
            status = "failed"
            failure_assigned = True
        elif output is None:
            status = "missing"
        else:
            status = "stale"
        counts[status] = counts.get(status, 0) + 1
        checkpoints.append(
            {
                "novel_id": novel_id,
                "asset_kind": DERIVED_ASSET_KIND_GRAPHITI,
                "chapter_number": chapter_number,
                "dagster_asset_key": asset_key,
                "status": status,
                "input_fingerprint": output.input_fingerprint if output else "",
                "partition_key": output.partition_key if output else partition_key,
                "source_trigger_version": current_version,
                "materialized_data_version": output.data_version if output else None,
                "dagster_run_id": output.dagster_run_id if output else run_id,
                "attempt_count": 0,
                "error": None,
                "details": dict(output.output_metadata or {}) if output else {},
                "output": (
                    {
                        "id": output.id,
                        "payload_hash": output.payload_hash,
                        "serializer": output.serializer,
                        "schema_version": output.schema_version,
                    }
                    if output
                    else None
                ),
                "deleted": deleted,
                "freshness": (
                    _freshness(output, settings=resolved_settings)
                    if asset_key == GRAPHITI_INGEST_ASSET_KEYS[-1]
                    else None
                ),
                "started_at": None,
                "finished_at": None,
                "updated_at": output.created_at if output else None,
            }
        )

    return {
        "novel_id": novel_id,
        "chapter_number": chapter_number,
        "asset_order": list(GRAPHITI_INGEST_ASSET_KEYS),
        "state_source": "dagster",
        "partition_key": partition_key,
        "source_trigger_version": current_version,
        "deleted": deleted,
        "summary": {"total": len(checkpoints), "by_status": counts},
        "checkpoints": checkpoints,
    }


def compare_state_summaries(
    legacy: dict[str, Any],
    native: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return structured per-asset state differences for dual-read telemetry."""

    legacy_by_key = {
        item["dagster_asset_key"]: item
        for item in legacy.get("checkpoints", [])
    }
    native_by_key = {
        item["dagster_asset_key"]: item
        for item in native.get("checkpoints", [])
    }
    differences = []
    for asset_key in GRAPHITI_INGEST_ASSET_KEYS:
        legacy_status = legacy_by_key.get(asset_key, {}).get("status", "missing")
        native_status = native_by_key.get(asset_key, {}).get("status", "missing")
        if legacy_status != native_status:
            differences.append(
                {
                    "dagster_asset_key": asset_key,
                    "legacy_status": legacy_status,
                    "native_status": native_status,
                }
            )
    return differences


__all__ = ["compare_state_summaries", "graphiti_native_state_summary"]
