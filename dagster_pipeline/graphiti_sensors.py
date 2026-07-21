"""Outbox-backed sensors for Graphiti chapter partitions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from dagster import (
    AddDynamicPartitionsRequest,
    ConfigurableResource,
    DagsterRunStatus,
    DefaultSensorStatus,
    RunRequest,
    RunStatusSensorContext,
    SensorResult,
    SkipReason,
    run_status_sensor,
    sensor,
)
from pydantic import Field, PrivateAttr

from app.config import get_settings

from .graphiti_jobs import graphiti_delete_job, graphiti_ingest_job
from .graphiti_partitions import GRAPHITI_PARTITIONS_NAME, encode_graphiti_partition_key
from .graphiti_run_gate import block_novel, is_novel_blocked

SENSOR_CURSOR_SCHEMA_VERSION = 1
SENSOR_BATCH_SIZE = 100

_ACTIVE_RUN_STATUSES = frozenset(
    {
        DagsterRunStatus.QUEUED,
        DagsterRunStatus.NOT_STARTED,
        DagsterRunStatus.STARTING,
        DagsterRunStatus.STARTED,
        DagsterRunStatus.CANCELING,
    }
)


@dataclass(frozen=True, slots=True)
class GraphitiChangeRecord:
    event_id: int
    novel_id: int
    chapter_number: int | None
    operation: str
    source_trigger_version: str
    retry_generation: int


class GraphitiChangeEventSource(ConfigurableResource):
    def fetch_after(self, event_id: int, *, limit: int) -> list[GraphitiChangeRecord]:
        raise NotImplementedError


class SessionFactoryGraphitiChangeEventSource(GraphitiChangeEventSource):
    _session_factory: Any = PrivateAttr(default=None)

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        if self._session_factory is None:
            from app.database import SessionLocal

            self._session_factory = SessionLocal

    def fetch_after(self, event_id: int, *, limit: int) -> list[GraphitiChangeRecord]:
        from app.models import GraphitiChangeEvent

        if self._session_factory is None:
            self.setup_for_execution(None)
        db = self._session_factory()
        try:
            rows = (
                db.query(GraphitiChangeEvent)
                .filter(GraphitiChangeEvent.event_id > int(event_id))
                .order_by(GraphitiChangeEvent.event_id.asc())
                .limit(int(limit))
                .all()
            )
            return [
                GraphitiChangeRecord(
                    event_id=int(row.event_id),
                    novel_id=int(row.novel_id),
                    chapter_number=(
                        int(row.chapter_number) if row.chapter_number is not None else None
                    ),
                    operation=row.operation,
                    source_trigger_version=row.source_trigger_version,
                    retry_generation=int(row.retry_generation or 0),
                )
                for row in rows
            ]
        finally:
            db.close()


class InMemoryGraphitiChangeEventSource(GraphitiChangeEventSource):
    records: list[dict[str, Any]] = Field(default_factory=list)

    def fetch_after(self, event_id: int, *, limit: int) -> list[GraphitiChangeRecord]:
        records = [
            GraphitiChangeRecord(**record)
            for record in self.records
            if int(record["event_id"]) > int(event_id)
        ]
        return sorted(records, key=lambda item: item.event_id)[:limit]


def encode_sensor_cursor(last_event_id: int) -> str:
    return json.dumps(
        {"schema_version": SENSOR_CURSOR_SCHEMA_VERSION, "last_event_id": int(last_event_id)},
        separators=(",", ":"),
        sort_keys=True,
    )


def decode_sensor_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        payload = json.loads(cursor)
        if payload["schema_version"] != SENSOR_CURSOR_SCHEMA_VERSION:
            raise ValueError("unsupported schema")
        event_id = int(payload["last_event_id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid Graphiti sensor cursor") from exc
    if event_id < 0:
        raise ValueError("Invalid Graphiti sensor cursor")
    return event_id


def job_kind_for_operation(operation: str) -> str:
    return "delete" if operation == "delete" else "ingest"


def _build_run_request(partition_key: str, event: GraphitiChangeRecord) -> RunRequest:
    job_kind = job_kind_for_operation(event.operation)
    if job_kind == "delete":
        run_key = (
            f"graphiti-delete:{partition_key}:{event.source_trigger_version}:"
            f"retry:{event.retry_generation}"
        )
        return RunRequest(
            job_name=graphiti_delete_job.name,
            partition_key=partition_key,
            run_key=run_key,
            tags={
                "graphiti/event_id": str(event.event_id),
                "graphiti/operation": event.operation,
                "graphiti/source_trigger_version": event.source_trigger_version,
                "graphiti/retry_generation": str(event.retry_generation),
                "novwr/workflow": "graphiti_delete",
                "novwr/novel_id": str(event.novel_id),
                "novwr/chapter_number": str(event.chapter_number),
                "novwr/asset_kind": "graphiti",
                "novwr/job_kind": "delete",
            },
        )
    run_key = (
        f"graphiti:{partition_key}:{event.source_trigger_version}:"
        f"retry:{event.retry_generation}"
    )
    return RunRequest(
        job_name=graphiti_ingest_job.name,
        partition_key=partition_key,
        run_key=run_key,
        tags={
            "graphiti/event_id": str(event.event_id),
            "graphiti/operation": event.operation,
            "graphiti/source_trigger_version": event.source_trigger_version,
            "graphiti/retry_generation": str(event.retry_generation),
            "novwr/workflow": "graphiti_ingest",
            "novwr/novel_id": str(event.novel_id),
            "novwr/chapter_number": str(event.chapter_number),
            "novwr/asset_kind": "graphiti",
            "novwr/job_kind": "ingest",
        },
    )


def _active_slots(instance) -> set[tuple[int, str]]:
    """Return (novel_id, job_kind) slots with active Graphiti runs."""
    slots: set[tuple[int, str]] = set()
    if instance is None:
        return slots
    try:
        records = instance.get_run_records(limit=50)
    except Exception:
        return slots
    for record in records:
        run = record.dagster_run
        if run.status not in _ACTIVE_RUN_STATUSES:
            continue
        tags = dict(run.tags or {})
        is_graphiti = (
            run.job_name in {graphiti_ingest_job.name, graphiti_delete_job.name}
            or tags.get("novwr/asset_kind") == "graphiti"
        )
        if not is_graphiti:
            continue
        novel_raw = tags.get("novwr/novel_id")
        if novel_raw is None or not str(novel_raw).isdigit():
            continue
        novel_id = int(novel_raw)
        if tags.get("novwr/job_kind") in {"ingest", "delete"}:
            job_kind = str(tags["novwr/job_kind"])
        elif run.job_name == graphiti_delete_job.name:
            job_kind = "delete"
        else:
            job_kind = "ingest"
        slots.add((novel_id, job_kind))
    return slots


def _collapse_partitions(
    records: list[GraphitiChangeRecord],
) -> tuple[
    list[str],
    dict[str, GraphitiChangeRecord],
    dict[str, int],
]:
    ordered_partitions: list[str] = []
    latest_by_partition: dict[str, GraphitiChangeRecord] = {}
    first_event_id_by_partition: dict[str, int] = {}
    for event in records:
        if event.chapter_number is None:
            raise ValueError(f"Event {event.event_id} has no chapter_number")
        partition_key = encode_graphiti_partition_key(
            event.novel_id, event.chapter_number
        )
        if partition_key not in latest_by_partition:
            ordered_partitions.append(partition_key)
            first_event_id_by_partition[partition_key] = event.event_id
        latest_by_partition[partition_key] = event
    return ordered_partitions, latest_by_partition, first_event_id_by_partition


def _fetch_after_pages(
    source: GraphitiChangeEventSource,
    *,
    after_event_id: int,
    page_size: int,
    max_scan: int,
) -> list[GraphitiChangeRecord]:
    """Page outbox after cursor up to max_scan events (C2: look past held head)."""
    page_size = max(int(page_size), 1)
    max_scan = max(int(max_scan), page_size)
    records: list[GraphitiChangeRecord] = []
    page_after = int(after_event_id)
    while len(records) < max_scan:
        limit = min(page_size, max_scan - len(records))
        page = source.fetch_after(page_after, limit=limit)
        if not page:
            break
        records.extend(page)
        page_after = int(page[-1].event_id)
        if len(page) < limit:
            break
    return records


def evaluate_graphiti_changes(
    *,
    source: GraphitiChangeEventSource,
    cursor: str | None,
    shadow: bool,
    batch_size: int = SENSOR_BATCH_SIZE,
    max_scan_events: int | None = None,
    instance: Any | None = None,
    respect_failure_gate: bool = False,
    enforce_serial_slots: bool = False,
) -> SensorResult | SkipReason:
    """Consume outbox events and emit RunRequests.

    When ``enforce_serial_slots`` is True (production sensor): at most one
    RunRequest per (novel_id, job_kind) per tick, skipping slots already active
    or blocked. Cursor never advances past the earliest held event.
    To avoid starving free novels beyond the first page (C2), serial mode pages
    the outbox up to ``max_scan_events`` (default ``batch_size * 5``, min 500).
    Unit tests keep defaults (batch emit, full cursor advance).
    """
    last_event_id = decode_sensor_cursor(cursor)
    page_size = max(int(batch_size), 1)

    if enforce_serial_slots and not shadow:
        scan_cap = (
            int(max_scan_events)
            if max_scan_events is not None
            else max(page_size * 5, 500)
        )
        records = _fetch_after_pages(
            source,
            after_event_id=last_event_id,
            page_size=page_size,
            max_scan=scan_cap,
        )
    else:
        records = source.fetch_after(last_event_id, limit=page_size)

    if not records:
        return SkipReason("No Graphiti change events")

    ordered_partitions, latest_by_partition, first_event_id_by_partition = (
        _collapse_partitions(records)
    )

    if shadow:
        return SensorResult(
            run_requests=[],
            dynamic_partitions_requests=[],
            cursor=encode_sensor_cursor(records[-1].event_id),
        )

    if not enforce_serial_slots:
        run_requests = [
            _build_run_request(pk, latest_by_partition[pk]) for pk in ordered_partitions
        ]
        return SensorResult(
            run_requests=run_requests,
            dynamic_partitions_requests=[
                AddDynamicPartitionsRequest(
                    GRAPHITI_PARTITIONS_NAME, sorted(set(ordered_partitions))
                )
            ],
            cursor=encode_sensor_cursor(records[-1].event_id),
        )

    active = _active_slots(instance)
    emitted_slots: set[tuple[int, str]] = set()
    run_requests: list[RunRequest] = []
    partition_keys_out: list[str] = []
    stuck_min: int | None = None

    for partition_key in ordered_partitions:
        event = latest_by_partition[partition_key]
        first_eid = first_event_id_by_partition[partition_key]
        novel_id = int(event.novel_id)
        job_kind = job_kind_for_operation(event.operation)
        slot = (novel_id, job_kind)

        if respect_failure_gate and is_novel_blocked(novel_id):
            stuck_min = first_eid if stuck_min is None else min(stuck_min, first_eid)
            continue
        if slot in active or slot in emitted_slots:
            stuck_min = first_eid if stuck_min is None else min(stuck_min, first_eid)
            continue

        run_requests.append(_build_run_request(partition_key, event))
        emitted_slots.add(slot)
        partition_keys_out.append(partition_key)

    if not run_requests and stuck_min is not None:
        return SkipReason(
            "Graphiti slots blocked or active; holding cursor for fair serial submit"
        )

    if stuck_min is None:
        new_cursor = records[-1].event_id
    else:
        safe = last_event_id
        for event in records:
            if event.event_id >= stuck_min:
                break
            safe = max(safe, event.event_id)
        new_cursor = safe

    if not run_requests:
        return SkipReason("No Graphiti change events ready to submit")

    return SensorResult(
        run_requests=run_requests,
        dynamic_partitions_requests=[
            AddDynamicPartitionsRequest(
                GRAPHITI_PARTITIONS_NAME, sorted(set(partition_keys_out))
            )
        ],
        cursor=encode_sensor_cursor(new_cursor),
    )


@sensor(
    name="graphiti_change_sensor",
    jobs=[graphiti_ingest_job, graphiti_delete_job],
    default_status=DefaultSensorStatus.RUNNING,
    minimum_interval_seconds=get_settings().graphiti_sensor_min_interval_seconds,
)
def graphiti_change_sensor(context, graphiti_change_event_source: GraphitiChangeEventSource):
    settings = get_settings()
    if not settings.graphiti_enabled:
        return SkipReason("graphiti is disabled")
    return evaluate_graphiti_changes(
        source=graphiti_change_event_source,
        cursor=context.cursor,
        shadow=False,
        batch_size=settings.graphiti_sensor_batch_size,
        instance=context.instance,
        respect_failure_gate=True,
        enforce_serial_slots=True,
    )


def _block_from_failed_run(context: RunStatusSensorContext, *, default_job_kind: str) -> SkipReason:
    dagster_run = context.dagster_run
    tags = dict(dagster_run.tags or {})
    novel_raw = tags.get("novwr/novel_id")
    if novel_raw is None or not str(novel_raw).isdigit():
        context.log.warning(
            "Graphiti failure gate skipped: missing novwr/novel_id on run %s",
            dagster_run.run_id,
        )
        return SkipReason("missing novwr/novel_id; gate not written")
    novel_id = int(novel_raw)
    chapter_raw = tags.get("novwr/chapter_number")
    chapter_number = (
        int(chapter_raw) if chapter_raw and str(chapter_raw).isdigit() else None
    )
    job_kind = tags.get("novwr/job_kind") or default_job_kind
    if job_kind not in {"ingest", "delete"}:
        job_kind = default_job_kind
    meta = block_novel(
        novel_id,
        run_id=dagster_run.run_id,
        job_kind=job_kind,
        chapter_number=chapter_number,
        partition_key=tags.get("dagster/partition"),
        message=(
            f"{dagster_run.job_name} failed after automatic step retries "
            f"(run_id={dagster_run.run_id})"
        ),
    )
    context.log.error(
        "Graphiti novel gate closed after hard failure run_id=%s novel=%s chapter=%s kind=%s",
        dagster_run.run_id,
        novel_id,
        chapter_number,
        job_kind,
    )
    return SkipReason(meta.get("message") or "novel blocked")


@run_status_sensor(
    run_status=DagsterRunStatus.FAILURE,
    name="graphiti_failure_gate_sensor",
    monitored_jobs=[graphiti_ingest_job, graphiti_delete_job],
    default_status=DefaultSensorStatus.RUNNING,
)
def graphiti_failure_gate_sensor(context: RunStatusSensorContext):
    """After op retries are exhausted, block that novel's automatic Graphiti queue."""
    job_name = context.dagster_run.job_name
    default_kind = "delete" if job_name == graphiti_delete_job.name else "ingest"
    return _block_from_failed_run(context, default_job_kind=default_kind)


__all__ = [
    "GraphitiChangeRecord",
    "GraphitiChangeEventSource",
    "InMemoryGraphitiChangeEventSource",
    "SessionFactoryGraphitiChangeEventSource",
    "decode_sensor_cursor",
    "encode_sensor_cursor",
    "evaluate_graphiti_changes",
    "graphiti_change_sensor",
    "graphiti_failure_gate_sensor",
    "job_kind_for_operation",
]
