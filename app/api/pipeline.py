"""Pipeline viewer API: asset graph, jobs, runs, events, and manual rerun.

Read-only endpoints query the persistent ``DagsterInstance`` and the unified
asset graph. ``POST /api/pipeline/runs`` writes a retry outbox event; the
active sensor submits the same named partitioned job used by automatic ingest.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_llm_config_dep
from app.core.auth import get_current_user_or_default
from app.core.dagster_runtime import (
    DAGSTER_TAG_ASSET_KIND,
    DAGSTER_TAG_CHAPTER_NUMBER,
    DAGSTER_TAG_NOVEL_ID,
    DAGSTER_TAG_WORKFLOW,
    get_dagster_instance,
    get_definitions,
)
from app.database import get_db
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.asset_state import graphiti_native_state_summary
from app.core.graphiti.output_protocol import GRAPHITI_INGEST_ASSET_KEYS
from app.core.graphiti.change_events import record_manual_retry
from app.models import Chapter, DerivedAssetJob, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _serialize_event_record(record) -> dict[str, Any] | None:
    """Convert a Dagster EventLogRecord into a lightweight JSON dict."""
    entry = record.event_log_entry
    if entry is None:
        return None

    dagster_event = entry.dagster_event
    event_type = (
        str(dagster_event.event_type_value) if dagster_event is not None else "LOG"
    )

    asset_key = None
    step_key = None
    metadata: dict[str, Any] = {}

    if dagster_event is not None:
        step_key = dagster_event.step_key
        if dagster_event.asset_key is not None:
            asset_key = dagster_event.asset_key.to_user_string()

        # ASSET_MATERIALIZATION carries output metadata
        mat = dagster_event.asset_materialization
        if mat is not None and hasattr(mat, "metadata_entries"):
            for entry_ in mat.metadata_entries:
                try:
                    metadata[entry_.label] = _render_metadata_value(
                        entry_.entry_data
                    )
                except Exception:
                    metadata[entry_.label] = str(entry_.entry_data)

        # ASSET_OBSERVATION similarly
        obs = dagster_event.asset_observation
        if obs is not None and hasattr(obs, "metadata_entries"):
            for entry_ in obs.metadata_entries:
                try:
                    metadata[entry_.label] = _render_metadata_value(
                        entry_.entry_data
                    )
                except Exception:
                    metadata[entry_.label] = str(entry_.entry_data)

    timestamp = None
    if record.timestamp is not None:
        timestamp = record.timestamp

    return {
        "type": event_type,
        "step_key": step_key,
        "asset_key": asset_key,
        "message": entry.user_message or entry.message or "",
        "level": entry.level if hasattr(entry, "level") else None,
        "metadata": metadata,
        "timestamp": timestamp,
    }


def _render_metadata_value(value: Any) -> Any:
    """Best-effort render a Dagster metadata value."""
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (dict, list)):
        return value
    try:
        if hasattr(value, "value"):
            return value.value
    except Exception:
        pass
    return str(value)


def _run_record_to_dict(record) -> dict[str, Any]:
    """Convert a Dagster RunRecord to a dictionary."""
    r = record.dagster_run
    return {
        "run_id": r.run_id,
        "job_name": r.job_name,
        "status": str(r.status.value) if hasattr(r.status, "value") else str(r.status),
        "tags": dict(r.tags or {}),
        "start_time": record.start_time,
        "end_time": record.end_time,
        "create_timestamp": (
            record.create_timestamp.isoformat()
            if record.create_timestamp is not None
            else None
        ),
    }


def _int_from_tag(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _run_context_from_tags(tags: dict[str, Any]) -> dict[str, Any]:
    return {
        "novel_id": _int_from_tag(tags.get(DAGSTER_TAG_NOVEL_ID)),
        "chapter_number": _int_from_tag(tags.get(DAGSTER_TAG_CHAPTER_NUMBER)),
        "asset_kind": tags.get(DAGSTER_TAG_ASSET_KIND),
        "workflow_key": tags.get(DAGSTER_TAG_WORKFLOW),
    }


def _last_failed_asset(checkpoint_summary: dict[str, Any] | None) -> str | None:
    if checkpoint_summary is None:
        return None
    for checkpoint in checkpoint_summary.get("checkpoints", []):
        if checkpoint.get("status") == "failed":
            return str(checkpoint.get("dagster_asset_key"))
    return None


def _checkpoint_summary_for_api(
    db: Session,
    *,
    novel_id: int,
    chapter_number: int | None,
) -> dict[str, Any]:
    instance = get_dagster_instance()
    if chapter_number is not None:
        return graphiti_native_state_summary(
            db,
            novel_id=novel_id,
            chapter_number=chapter_number,
            instance=instance,
        )

    chapter_numbers = (
        db.query(Chapter.chapter_number)
        .filter(Chapter.novel_id == novel_id)
        .order_by(Chapter.chapter_number)
        .all()
    )
    checkpoints = []
    for row in chapter_numbers:
        summary = graphiti_native_state_summary(
            db,
            novel_id=novel_id,
            chapter_number=int(row[0]),
            instance=instance,
        )
        checkpoints.extend(summary["checkpoints"])
    counts: dict[str, int] = {}
    for checkpoint in checkpoints:
        status = str(checkpoint["status"])
        counts[status] = counts.get(status, 0) + 1
    return {
        "novel_id": novel_id,
        "chapter_number": None,
        "asset_order": list(GRAPHITI_INGEST_ASSET_KEYS),
        "state_source": "dagster",
        "summary": {"total": len(checkpoints), "by_status": counts},
        "checkpoints": checkpoints,
    }


def _graphiti_run_payload(
    db: Session,
    *,
    asset_kind: str,
    novel_id: int,
    chapter_number: int | None,
    result: Any | None = None,
) -> dict[str, Any]:
    if asset_kind != DERIVED_ASSET_KIND_GRAPHITI or chapter_number is None:
        return {
            "asset_checkpoints": None,
            "resume_from_asset": getattr(result, "resume_from_asset", None),
            "skipped_assets": list(getattr(result, "skipped_asset_keys", []) or []),
            "last_failed_asset": None,
        }
    checkpoints = _checkpoint_summary_for_api(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
    )
    return {
        "asset_checkpoints": checkpoints,
        "resume_from_asset": getattr(result, "resume_from_asset", None),
        "skipped_assets": list(getattr(result, "skipped_asset_keys", []) or []),
        "last_failed_asset": _last_failed_asset(checkpoints),
    }


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------


@router.get("/assets")
def get_assets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
):
    """Return asset nodes and dependency edges for the asset graph."""
    defs = get_definitions()
    graph = defs.resolve_asset_graph()
    nodes: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for key in sorted(graph.get_all_asset_keys(), key=str):
        key_str = key.to_user_string()
        if key_str in seen_keys:
            continue
        seen_keys.add(key_str)
        node_def = graph.get(key)
        jobs: list[str] = []
        if hasattr(node_def, "job_names"):
            jobs = list(node_def.job_names)
        nodes.append(
            {
                "key": key_str,
                "group_name": getattr(node_def, "group_name", ""),
                "parents": [
                    p.to_user_string() for p in (node_def.parent_keys or [])
                ],
                "children": [
                    c.to_user_string() for c in (node_def.child_keys or [])
                ],
                "jobs": jobs,
            }
        )
    return {"nodes": nodes}


@router.get("/jobs")
def get_jobs(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
):
    """Return available pipeline jobs."""
    defs = get_definitions()
    graph = defs.resolve_asset_graph()
    jobs = []
    for job in defs.jobs or []:
        asset_keys: list[str] = []
        sel = getattr(job, "selection", None)
        if sel is not None and hasattr(sel, "resolve"):
            try:
                resolved = sel.resolve(graph)
                asset_keys = sorted([k.to_user_string() for k in resolved])
            except Exception:
                pass
        jobs.append(
            {
                "name": job.name,
                "description": getattr(job, "description", None),
                "asset_selection": asset_keys,
            }
        )
    return {"jobs": jobs}


@router.get("/checkpoints")
def get_checkpoints(
    novel_id: int = Query(..., ge=1),
    chapter_number: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
):
    """Return Graphiti per-asset checkpoint status for a novel/chapter."""
    return _checkpoint_summary_for_api(
        db,
        novel_id=novel_id,
        chapter_number=chapter_number,
    )


@router.get("/runs")
def get_runs(
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    novel_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
):
    """Return paginated run history from the persistent DagsterInstance.

    Each run is enriched with business context from ``DerivedAssetJob``
    (novel_id, asset_kind, chapter_number) via ``dagster_run_id`` backlink.
    When ``novel_id`` is given, only runs bound to that novel are returned.
    """
    try:
        instance = get_dagster_instance()
    except Exception:
        logger.exception("Failed to get DagsterInstance for runs listing")
        return {"runs": [], "next_cursor": None}

    records = instance.get_run_records(limit=limit, cursor=cursor, ascending=False)

    # Collect run_ids to batch-fetch DerivedAssetJob rows
    run_ids = [r.dagster_run.run_id for r in records]
    job_by_run_id: dict[str, DerivedAssetJob] = {}
    if run_ids:
        jobs = (
            db.query(DerivedAssetJob)
            .filter(DerivedAssetJob.dagster_run_id.in_(run_ids))
            .all()
        )
        for job in jobs:
            if job.dagster_run_id:
                job_by_run_id[job.dagster_run_id] = job

    runs = []
    for record in records:
        r = _run_record_to_dict(record)
        tag_context = _run_context_from_tags(r["tags"])
        matching_job = job_by_run_id.get(r["run_id"])
        if matching_job is not None:
            r["novel_id"] = matching_job.novel_id
            r["asset_kind"] = matching_job.asset_kind
            r["chapter_number"] = matching_job.chapter_number
            r["job_status"] = matching_job.status
            r["workflow_key"] = tag_context["workflow_key"]
            r.update(
                {
                    **_graphiti_run_payload(
                        db,
                        asset_kind=matching_job.asset_kind,
                        novel_id=matching_job.novel_id,
                        chapter_number=matching_job.chapter_number,
                    ),
                    "resume_from_asset": (matching_job.result or {}).get("resume_from_asset"),
                    "skipped_assets": (matching_job.result or {}).get("skipped_assets", []),
                }
            )
        else:
            r["novel_id"] = tag_context["novel_id"]
            r["asset_kind"] = tag_context["asset_kind"]
            r["chapter_number"] = tag_context["chapter_number"]
            r["job_status"] = None
            r["workflow_key"] = tag_context["workflow_key"]
            r.update(
                _graphiti_run_payload(
                    db,
                    asset_kind=tag_context["asset_kind"],
                    novel_id=tag_context["novel_id"],
                    chapter_number=tag_context["chapter_number"],
                )
                if (
                    tag_context["asset_kind"] == DERIVED_ASSET_KIND_GRAPHITI
                    and tag_context["novel_id"] is not None
                    and tag_context["chapter_number"] is not None
                )
                else {
                    "asset_checkpoints": None,
                    "resume_from_asset": None,
                    "skipped_assets": [],
                    "last_failed_asset": None,
                }
            )
        if novel_id is not None and r.get("novel_id") != novel_id:
            continue
        runs.append(r)

    next_cursor = records[-1].storage_id if records else None
    return {"runs": runs, "next_cursor": next_cursor}


@router.get("/runs/{run_id}/events")
def get_run_events(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
):
    """Stream NDJSON events for a specific Dagster run.

    Uses the same StreamingResponse NDJSON pattern as ``novels.py`` (line ~1072).
    """

    def event_generator():
        try:
            instance = get_dagster_instance()
        except Exception:
            yield json.dumps(
                {"type": "error", "message": "DagsterInstance unavailable"},
                ensure_ascii=False,
            ) + "\n"
            return

        connection = instance.get_records_for_run(run_id, ascending=True)
        records = getattr(connection, "records", [])
        if not records:
            yield json.dumps(
                {"type": "error", "message": f"Run {run_id} not found or has no events"},
                ensure_ascii=False,
            ) + "\n"
            return

        for record in records:
            event_data = _serialize_event_record(record)
            if event_data is None:
                continue
            yield json.dumps(event_data, ensure_ascii=False, default=str) + "\n"

    return StreamingResponse(event_generator(), media_type="application/x-ndjson")


@router.post("/runs")
def trigger_run(
    body: dict[str, Any],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user_or_default),
    _llm_config: dict | None = Depends(get_llm_config_dep),
):
    """Record a manual Graphiti retry for the active Dagster sensor."""
    asset_kind = str(body.get("asset_kind", "")).strip()
    novel_id = body.get("novel_id")
    chapter_number = body.get("chapter_number")

    if not asset_kind:
        raise HTTPException(status_code=400, detail="asset_kind is required")
    if asset_kind != DERIVED_ASSET_KIND_GRAPHITI:
        raise HTTPException(status_code=400, detail="only graphiti retries are supported")
    if novel_id is None:
        raise HTTPException(status_code=400, detail="novel_id is required")
    try:
        novel_id = int(novel_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="novel_id must be an integer")
    if chapter_number is not None:
        try:
            chapter_number = int(chapter_number)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="chapter_number must be an integer")

    if chapter_number is None:
        raise HTTPException(
            status_code=400,
            detail="chapter_number is required for graphiti retry",
        )
    chapter = (
        db.query(Chapter)
        .filter(
            Chapter.novel_id == novel_id,
            Chapter.chapter_number == chapter_number,
        )
        .first()
    )
    if chapter is None:
        raise HTTPException(status_code=404, detail="chapter not found")
    event = record_manual_retry(
        db,
        chapter=chapter,
        event_metadata={"requested_by_user_id": current_user.id},
    )
    db.commit()
    return {
        "run_id": None,
        "success": True,
        "status": "queued",
        "request_id": f"graphiti-change-{event.event_id}",
        "event_id": event.event_id,
        "asset_kind": asset_kind,
        "novel_id": novel_id,
        "chapter_number": chapter_number,
    }
