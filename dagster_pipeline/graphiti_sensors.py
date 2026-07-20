"""Outbox-backed sensors for Graphiti chapter partitions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from dagster import (
    AddDynamicPartitionsRequest,
    ConfigurableResource,
    DefaultSensorStatus,
    RunRequest,
    SensorResult,
    SkipReason,
    sensor,
)
from pydantic import Field, PrivateAttr

from app.config import get_settings

from .graphiti_jobs import graphiti_delete_job, graphiti_ingest_job
from .graphiti_partitions import GRAPHITI_PARTITIONS_NAME, encode_graphiti_partition_key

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


def evaluate_graphiti_changes(
    *,
    source: GraphitiChangeEventSource,
    cursor: str | None,
    shadow: bool,
    batch_size: int = SENSOR_BATCH_SIZE,
) -> SensorResult | SkipReason:
    last_event_id = decode_sensor_cursor(cursor)
    records = source.fetch_after(last_event_id, limit=max(int(batch_size), 1))
    if not records:
        return SkipReason("No Graphiti change events")

    latest_by_partition: dict[str, GraphitiChangeRecord] = {}
    for event in records:
        if event.chapter_number is None:
            raise ValueError(f"Event {event.event_id} has no chapter_number")
        partition_key = encode_graphiti_partition_key(
            event.novel_id, event.chapter_number
        )
        latest_by_partition[partition_key] = event

    partition_keys: list[str] = []
    run_requests: list[RunRequest] = []
    for partition_key, event in latest_by_partition.items():
        partition_keys.append(partition_key)
        if shadow:
            continue
        if event.operation == "delete":
            run_key = (
                f"graphiti-delete:{partition_key}:{event.source_trigger_version}:"
                f"retry:{event.retry_generation}"
            )
            run_requests.append(
                RunRequest(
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
            )
            continue
        run_key = (
            f"graphiti:{partition_key}:{event.source_trigger_version}:"
            f"retry:{event.retry_generation}"
        )
        run_requests.append(
            RunRequest(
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
        )
    return SensorResult(
        run_requests=run_requests,
        dynamic_partitions_requests=(
            []
            if shadow
            else [
                AddDynamicPartitionsRequest(
                    GRAPHITI_PARTITIONS_NAME, sorted(set(partition_keys))
                )
            ]
        ),
        cursor=encode_sensor_cursor(records[-1].event_id),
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
    )


__all__ = [
    "GraphitiChangeRecord",
    "GraphitiChangeEventSource",
    "InMemoryGraphitiChangeEventSource",
    "SessionFactoryGraphitiChangeEventSource",
    "decode_sensor_cursor",
    "encode_sensor_cursor",
    "evaluate_graphiti_changes",
    "graphiti_change_sensor",
]
