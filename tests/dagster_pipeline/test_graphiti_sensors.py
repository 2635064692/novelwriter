from __future__ import annotations

import pytest
from dagster import SensorResult, SkipReason

from dagster_pipeline.graphiti_sensors import (
    GraphitiChangeEventSource,
    GraphitiChangeRecord,
    InMemoryGraphitiChangeEventSource,
    decode_sensor_cursor,
    encode_sensor_cursor,
    evaluate_graphiti_changes,
    graphiti_change_sensor,
)


def _source(*records):
    return InMemoryGraphitiChangeEventSource(records=list(records))


def _event(event_id=1, operation="update", version="v", generation=0):
    return {
        "event_id": event_id,
        "novel_id": 2,
        "chapter_number": 3,
        "operation": operation,
        "source_trigger_version": version,
        "retry_generation": generation,
    }


def test_cursor_round_trip_and_validation():
    assert decode_sensor_cursor(encode_sensor_cursor(42)) == 42
    with pytest.raises(ValueError):
        decode_sensor_cursor('{"schema_version":2,"last_event_id":42}')


def test_empty_source_skips_without_advancing_cursor():
    result = evaluate_graphiti_changes(source=_source(), cursor=None, shadow=False)
    assert isinstance(result, SkipReason)


def test_active_sensor_adds_partition_and_submits_partition_run():
    result = evaluate_graphiti_changes(source=_source(_event()), cursor=None, shadow=False)
    assert isinstance(result, SensorResult)
    assert result.cursor == encode_sensor_cursor(1)
    assert result.run_requests[0].partition_key == "v1:2:3"
    assert result.run_requests[0].job_name == "graphiti_ingest_job"
    assert result.run_requests[0].run_key == "graphiti:v1:2:3:v:retry:0"
    assert result.dynamic_partitions_requests[0].partition_keys == ["v1:2:3"]


def test_delete_submits_graphiti_delete_job():
    result = evaluate_graphiti_changes(
        source=_source(_event(operation="delete", version="deleted")),
        cursor=None,
        shadow=False,
    )
    assert isinstance(result, SensorResult)
    assert len(result.run_requests) == 1
    req = result.run_requests[0]
    assert req.job_name == "graphiti_delete_job"
    assert req.partition_key == "v1:2:3"
    assert req.run_key == "graphiti-delete:v1:2:3:deleted:retry:0"
    assert req.tags["novwr/workflow"] == "graphiti_delete"
    assert req.tags["graphiti/operation"] == "delete"
    assert result.dynamic_partitions_requests[0].partition_keys == ["v1:2:3"]


def test_shadow_has_independent_cursor_but_no_side_effect_requests():
    result = evaluate_graphiti_changes(source=_source(_event()), cursor=None, shadow=True)
    assert isinstance(result, SensorResult)
    assert result.cursor == encode_sensor_cursor(1)
    assert result.run_requests == []
    assert result.dynamic_partitions_requests == []


def test_latest_event_per_partition_wins_within_batch():
    result = evaluate_graphiti_changes(
        source=_source(
            _event(1),
            _event(2),
            _event(3, operation="retry", generation=1),
        ),
        cursor=None,
        shadow=False,
    )
    assert len(result.run_requests) == 1
    assert result.run_requests[0].run_key.endswith(":retry:1")
    assert result.run_requests[0].tags["graphiti/event_id"] == "3"


def test_latest_delete_supersedes_earlier_update_in_same_batch():
    result = evaluate_graphiti_changes(
        source=_source(
            _event(1, operation="update", version="old"),
            _event(2, operation="delete", version="deleted"),
        ),
        cursor=None,
        shadow=False,
    )

    assert len(result.run_requests) == 1
    assert result.run_requests[0].job_name == "graphiti_delete_job"
    assert result.run_requests[0].tags["graphiti/event_id"] == "2"
    assert result.cursor == encode_sensor_cursor(2)
    assert result.dynamic_partitions_requests[0].partition_keys == ["v1:2:3"]


def test_cursor_resumes_strictly_after_last_event_and_orders_events():
    source = _source(_event(3, version="c"), _event(2, version="b"), _event(1, version="a"))
    result = evaluate_graphiti_changes(
        source=source, cursor=encode_sensor_cursor(1), shadow=False
    )
    assert [request.tags["graphiti/event_id"] for request in result.run_requests] == ["3"]
    assert decode_sensor_cursor(result.cursor) == 3


def test_malformed_event_fails_before_cursor_can_advance():
    class MalformedSource(GraphitiChangeEventSource):
        def fetch_after(self, event_id, *, limit):
            return [GraphitiChangeRecord(1, 2, None, "update", "v", 0)]

    with pytest.raises(ValueError):
        evaluate_graphiti_changes(
            source=MalformedSource(),
            cursor=None,
            shadow=False,
        )


def test_active_sensor_is_terminal_native_path():
    assert graphiti_change_sensor.name == "graphiti_change_sensor"
    job_names = {job.name for job in graphiti_change_sensor.jobs}
    assert job_names == {"graphiti_ingest_job", "graphiti_delete_job"}
    assert graphiti_change_sensor.has_jobs
    assert graphiti_change_sensor.default_status.value == "RUNNING"


def test_active_sensor_skips_when_graphiti_disabled(monkeypatch):
    from types import SimpleNamespace

    from dagster import build_sensor_context

    monkeypatch.setattr(
        "dagster_pipeline.graphiti_sensors.get_settings",
        lambda: SimpleNamespace(graphiti_enabled=False, graphiti_sensor_batch_size=100),
    )
    context = build_sensor_context(
        resources={"graphiti_change_event_source": _source(_event())},
        cursor=None,
    )
    tick = graphiti_change_sensor.evaluate_tick(context)
    assert tick.skip_message == "graphiti is disabled"
