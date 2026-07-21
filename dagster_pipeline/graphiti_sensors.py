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
from .graphiti_run_gate import block_after_failure, read_gate, skip_reason_message

SENSOR_CURSOR_SCHEMA_VERSION = 1
SENSOR_BATCH_SIZE = 100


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


def _build_run_request(partition_key: str, event: GraphitiChangeRecord) -> RunRequest:
    if event.operation == "delete":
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
        },
    )


def evaluate_graphiti_changes(
    *,
    source: GraphitiChangeEventSource,
    cursor: str | None,
    shadow: bool,
    batch_size: int = SENSOR_BATCH_SIZE,
    serial_submit: bool = False,
    respect_failure_gate: bool = False,
) -> SensorResult | SkipReason:
    """Consume outbox events and emit RunRequests.

    Defaults keep historical batch behavior for unit tests.
    Production sensor enables ``serial_submit`` and ``respect_failure_gate``.
    """
    if not shadow and respect_failure_gate:
        gate = read_gate()
        if gate is not None:
            return SkipReason(skip_reason_message(gate))

    last_event_id = decode_sensor_cursor(cursor)
    records = source.fetch_after(last_event_id, limit=max(int(batch_size), 1))
    if not records:
        return SkipReason("No Graphiti change events")

    # Preserve first-seen partition order (outbox order).
    ordered_partitions: list[str] = []
    latest_by_partition: dict[str, GraphitiChangeRecord] = {}
    for event in records:
        if event.chapter_number is None:
            raise ValueError(f"Event {event.event_id} has no chapter_number")
        partition_key = encode_graphiti_partition_key(
            event.novel_id, event.chapter_number
        )
        if partition_key not in latest_by_partition:
            ordered_partitions.append(partition_key)
        latest_by_partition[partition_key] = event

    if shadow:
        return SensorResult(
            run_requests=[],
            dynamic_partitions_requests=[],
            cursor=encode_sensor_cursor(records[-1].event_id),
        )

    if serial_submit:
        # One RunRequest per tick; hold cursor so later partitions remain pending.
        first_key = ordered_partitions[0]
        first_event = latest_by_partition[first_key]
        cursor_event_id = first_event.event_id
        for event in records:
            pk = encode_graphiti_partition_key(
                event.novel_id, event.chapter_number or 0
            )
            if pk == first_key:
                cursor_event_id = max(cursor_event_id, event.event_id)
        run_requests = [_build_run_request(first_key, first_event)]
        return SensorResult(
            run_requests=run_requests,
            dynamic_partitions_requests=[
                AddDynamicPartitionsRequest(GRAPHITI_PARTITIONS_NAME, [first_key])
            ],
            cursor=encode_sensor_cursor(cursor_event_id),
        )

    # Batch mode (tests / optional): one request per distinct partition in the batch.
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


def _has_active_graphiti_runs(instance) -> bool:
    """True if a graphiti ingest/delete run is queued or executing."""
    from dagster import DagsterRunStatus

    active = {
        DagsterRunStatus.QUEUED,
        DagsterRunStatus.NOT_STARTED,
        DagsterRunStatus.STARTING,
        DagsterRunStatus.STARTED,
        DagsterRunStatus.CANCELING,
    }
    try:
        records = instance.get_run_records(limit=50)
    except Exception:
        return False
    for record in records:
        run = record.dagster_run
        if run.status not in active:
            continue
        if run.job_name in {graphiti_ingest_job.name, graphiti_delete_job.name}:
            return True
        tags = run.tags or {}
        if tags.get("novwr/asset_kind") == "graphiti":
            return True
    return False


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
    # True serial: do not enqueue the next chapter while one is still active.
    if _has_active_graphiti_runs(context.instance):
        return SkipReason("Graphiti run already active; waiting for serial slot")
    return evaluate_graphiti_changes(
        source=graphiti_change_event_source,
        cursor=context.cursor,
        shadow=False,
        batch_size=settings.graphiti_sensor_batch_size,
        serial_submit=True,
        respect_failure_gate=True,
    )


@run_status_sensor(
    run_status=DagsterRunStatus.FAILURE,
    name="graphiti_ingest_failure_gate_sensor",
    monitored_jobs=[graphiti_ingest_job],
    default_status=DefaultSensorStatus.RUNNING,
)
def graphiti_ingest_failure_gate_sensor(context: RunStatusSensorContext):
    """After op retries are exhausted, halt further ingest queue submission."""
    dagster_run = context.dagster_run
    tags = dict(dagster_run.tags or {})
    novel_raw = tags.get("novwr/novel_id")
    chapter_raw = tags.get("novwr/chapter_number")
    novel_id = int(novel_raw) if novel_raw and str(novel_raw).isdigit() else None
    chapter_number = (
        int(chapter_raw) if chapter_raw and str(chapter_raw).isdigit() else None
    )
    block_after_failure(
        run_id=dagster_run.run_id,
        novel_id=novel_id,
        chapter_number=chapter_number,
        partition_key=tags.get("dagster/partition"),
        message=(
            f"graphiti_ingest_job failed after automatic step retries "
            f"(run_id={dagster_run.run_id})"
        ),
    )
    context.log.error(
        "Graphiti ingest queue halted after hard failure run_id=%s novel=%s chapter=%s",
        dagster_run.run_id,
        novel_id,
        chapter_number,
    )
    return SkipReason(skip_reason_message())


__all__ = [
    "GraphitiChangeRecord",
    "GraphitiChangeEventSource",
    "InMemoryGraphitiChangeEventSource",
    "SessionFactoryGraphitiChangeEventSource",
    "decode_sensor_cursor",
    "encode_sensor_cursor",
    "evaluate_graphiti_changes",
    "graphiti_change_sensor",
    "graphiti_ingest_failure_gate_sensor",
]
