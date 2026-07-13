"""Graphiti asset checkpoint domain helpers.

This module owns resume-planning decisions. IO managers persist/load values;
they do not decide which assets may be skipped.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.models import Chapter, PipelineAssetCheckpoint, PipelineAssetOutput


GRAPHITI_SOURCE_CHAPTERS = "graphiti_source_chapters"
CHAPTER_SUMMARY_PAYLOAD = "chapter_summary_payload"
GRAPHITI_EPISODE_REQUESTS = "graphiti_episode_requests"
CHAPTER_GRAPH_PAYLOAD = "chapter_graph_payload"
GRAPHITI_INGEST_RESULT = "graphiti_ingest_result"
GRAPHITI_INGEST_STATUS = "graphiti_ingest_status"

GRAPHITI_INGEST_ASSET_KEYS: tuple[str, ...] = (
    GRAPHITI_SOURCE_CHAPTERS,
    CHAPTER_SUMMARY_PAYLOAD,
    GRAPHITI_EPISODE_REQUESTS,
    CHAPTER_GRAPH_PAYLOAD,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_INGEST_STATUS,
)

CHECKPOINT_STATUS_COMPLETED = "completed"
CHECKPOINT_STATUS_FAILED = "failed"
CHECKPOINT_STATUS_STALE = "stale"

GRAPHITI_CHECKPOINT_SCHEMA_VERSION = "graphiti-checkpoint-v1"


@dataclass(slots=True, frozen=True)
class ResumePlan:
    selected_asset_keys: tuple[str, ...]
    skipped_asset_keys: tuple[str, ...]
    resume_from_asset: str | None

    @property
    def is_cache_hit(self) -> bool:
        return not self.selected_asset_keys


class CheckpointPlanner:
    """Plan the suffix of a linear asset chain that must be materialized."""

    @staticmethod
    def plan(
        *,
        asset_order: Iterable[str] = GRAPHITI_INGEST_ASSET_KEYS,
        completed_assets: set[str],
        from_asset: str | None = None,
    ) -> ResumePlan:
        ordered = tuple(asset_order)
        if from_asset is not None:
            if from_asset not in ordered:
                raise ValueError(f"Unknown Graphiti asset: {from_asset}")
            start_index = ordered.index(from_asset)
        else:
            start_index = next(
                (idx for idx, key in enumerate(ordered) if key not in completed_assets),
                len(ordered),
            )

        return ResumePlan(
            selected_asset_keys=ordered[start_index:],
            skipped_asset_keys=ordered[:start_index],
            resume_from_asset=ordered[start_index] if start_index < len(ordered) else None,
        )


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).astimezone(timezone.utc).replace(tzinfo=None)


def stable_json_hash(payload: object) -> str:
    """Return a stable SHA-256 hash for JSON-compatible payloads."""
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _checkpoint_to_summary(row: PipelineAssetCheckpoint) -> dict[str, object]:
    output = None
    if row.output_id is not None:
        output = {
            "id": row.output_id,
            "payload_hash": row.details.get("payload_hash") if row.details else None,
            "serializer": row.details.get("serializer") if row.details else None,
            "schema_version": row.details.get("schema_version") if row.details else None,
        }
    return {
        "novel_id": int(row.novel_id),
        "asset_kind": row.asset_kind,
        "chapter_number": int(row.chapter_number),
        "dagster_asset_key": row.dagster_asset_key,
        "status": row.status,
        "input_fingerprint": row.input_fingerprint,
        "dagster_run_id": row.dagster_run_id,
        "attempt_count": int(row.attempt_count or 0),
        "error": row.error,
        "details": dict(row.details or {}),
        "output": output,
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "updated_at": _iso(row.updated_at),
    }


def empty_graphiti_checkpoint_summary(
    *,
    novel_id: int,
    chapter_number: int | None = None,
) -> dict[str, object]:
    return {
        "novel_id": int(novel_id),
        "chapter_number": int(chapter_number) if chapter_number is not None else None,
        "asset_order": list(GRAPHITI_INGEST_ASSET_KEYS),
        "summary": {
            "total": 0,
            "by_status": {},
        },
        "checkpoints": [],
    }


def graphiti_checkpoint_summary(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int | None = None,
) -> dict[str, object]:
    """Return per-asset checkpoint summary for API/UI consumers."""
    query = db.query(PipelineAssetCheckpoint).filter(
        PipelineAssetCheckpoint.novel_id == novel_id,
        PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
    )
    if chapter_number is not None:
        query = query.filter(PipelineAssetCheckpoint.chapter_number == chapter_number)

    rows = query.all()
    order = {key: idx for idx, key in enumerate(GRAPHITI_INGEST_ASSET_KEYS)}
    rows.sort(key=lambda row: (row.chapter_number, order.get(row.dagster_asset_key, 999)))
    checkpoints = [_checkpoint_to_summary(row) for row in rows]
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.status] = counts.get(row.status, 0) + 1
    summary = empty_graphiti_checkpoint_summary(
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    summary["summary"] = {
        "total": len(checkpoints),
        "by_status": counts,
    }
    summary["checkpoints"] = checkpoints
    return summary


def graphiti_source_fingerprint(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    model_name: str,
) -> str:
    """Fingerprint the chapter source and extraction schema for resume safety."""
    chapter = (
        db.query(
            Chapter.id,
            Chapter.chapter_number,
            Chapter.title,
            Chapter.content,
        )
        .filter(
            Chapter.novel_id == novel_id,
            Chapter.chapter_number == chapter_number,
        )
        .first()
    )
    if chapter is None:
        return stable_json_hash(
            {
                "schema": GRAPHITI_CHECKPOINT_SCHEMA_VERSION,
                "novel_id": novel_id,
                "chapter_number": chapter_number,
                "missing": True,
                "model_name": model_name,
            }
        )

    chapter_id, number, title, content = chapter
    return stable_json_hash(
        {
            "schema": GRAPHITI_CHECKPOINT_SCHEMA_VERSION,
            "novel_id": novel_id,
            "chapter_id": int(chapter_id),
            "chapter_number": int(number),
            "title": title or "",
            "content": content or "",
            "model_name": model_name,
        }
    )


def completed_graphiti_assets(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    input_fingerprint: str,
) -> set[str]:
    rows = (
        db.query(PipelineAssetCheckpoint.dagster_asset_key)
        .filter(
            PipelineAssetCheckpoint.novel_id == novel_id,
            PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetCheckpoint.chapter_number == chapter_number,
            PipelineAssetCheckpoint.input_fingerprint == input_fingerprint,
            PipelineAssetCheckpoint.status == CHECKPOINT_STATUS_COMPLETED,
        )
        .all()
    )
    return {str(row[0]) for row in rows}


def mark_graphiti_checkpoints_stale(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
) -> int:
    """Mark existing checkpoint rows stale after chapter source changes."""
    return (
        db.query(PipelineAssetCheckpoint)
        .filter(
            PipelineAssetCheckpoint.novel_id == novel_id,
            PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetCheckpoint.chapter_number == chapter_number,
        )
        .update(
            {
                PipelineAssetCheckpoint.status: CHECKPOINT_STATUS_STALE,
                PipelineAssetCheckpoint.error: None,
                PipelineAssetCheckpoint.updated_at: _utcnow_naive(),
            },
            synchronize_session=False,
        )
    )


def mark_graphiti_checkpoint_failed(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    asset_key: str,
    input_fingerprint: str,
    dagster_run_id: str | None,
    error: str,
) -> None:
    checkpoint = (
        db.query(PipelineAssetCheckpoint)
        .filter(
            PipelineAssetCheckpoint.novel_id == novel_id,
            PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetCheckpoint.chapter_number == chapter_number,
            PipelineAssetCheckpoint.dagster_asset_key == asset_key,
        )
        .first()
    )
    if checkpoint is None:
        checkpoint = PipelineAssetCheckpoint(
            novel_id=novel_id,
            asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
            chapter_number=chapter_number,
            dagster_asset_key=asset_key,
            input_fingerprint=input_fingerprint,
            status=CHECKPOINT_STATUS_FAILED,
        )
        db.add(checkpoint)

    checkpoint.status = CHECKPOINT_STATUS_FAILED
    checkpoint.input_fingerprint = input_fingerprint
    checkpoint.dagster_run_id = dagster_run_id
    checkpoint.error = error
    checkpoint.attempt_count = int(checkpoint.attempt_count or 0) + 1
    checkpoint.finished_at = _utcnow_naive()


def prune_graphiti_asset_outputs(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int,
    dagster_asset_key: str,
    keep_latest: int,
) -> int:
    """Delete old Graphiti output versions not referenced by current checkpoint."""
    keep_latest = max(int(keep_latest or 0), 1)
    outputs = (
        db.query(PipelineAssetOutput)
        .filter(
            PipelineAssetOutput.novel_id == novel_id,
            PipelineAssetOutput.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetOutput.chapter_number == chapter_number,
            PipelineAssetOutput.dagster_asset_key == dagster_asset_key,
        )
        .order_by(desc(PipelineAssetOutput.created_at), desc(PipelineAssetOutput.id))
        .all()
    )
    if len(outputs) <= keep_latest:
        return 0

    current_output_ids = {
        row[0]
        for row in db.query(PipelineAssetCheckpoint.output_id)
        .filter(
            PipelineAssetCheckpoint.novel_id == novel_id,
            PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            PipelineAssetCheckpoint.chapter_number == chapter_number,
            PipelineAssetCheckpoint.output_id.is_not(None),
        )
        .all()
    }
    keep_ids = {output.id for output in outputs[:keep_latest]} | current_output_ids
    delete_ids = [output.id for output in outputs if output.id not in keep_ids]
    if not delete_ids:
        return 0
    return (
        db.query(PipelineAssetOutput)
        .filter(PipelineAssetOutput.id.in_(delete_ids))
        .delete(synchronize_session=False)
    )


__all__ = [
    "CHAPTER_GRAPH_PAYLOAD",
    "CHECKPOINT_STATUS_COMPLETED",
    "CHECKPOINT_STATUS_FAILED",
    "CHECKPOINT_STATUS_STALE",
    "CheckpointPlanner",
    "GRAPHITI_CHECKPOINT_SCHEMA_VERSION",
    "CHAPTER_SUMMARY_PAYLOAD",
    "empty_graphiti_checkpoint_summary",
    "GRAPHITI_EPISODE_REQUESTS",
    "GRAPHITI_INGEST_ASSET_KEYS",
    "GRAPHITI_INGEST_RESULT",
    "GRAPHITI_INGEST_STATUS",
    "GRAPHITI_SOURCE_CHAPTERS",
    "ResumePlan",
    "completed_graphiti_assets",
    "graphiti_checkpoint_summary",
    "graphiti_source_fingerprint",
    "mark_graphiti_checkpoint_failed",
    "mark_graphiti_checkpoints_stale",
    "prune_graphiti_asset_outputs",
    "stable_json_hash",
]
