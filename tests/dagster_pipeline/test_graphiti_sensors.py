from __future__ import annotations

from types import SimpleNamespace

import pytest
from dagster import SensorResult, SkipReason, build_sensor_context

from dagster_pipeline.graphiti_sensors import (
    GraphitiChangeEventSource,
    GraphitiChangeRecord,
    InMemoryGraphitiChangeEventSource,
    decode_sensor_cursor,
    encode_sensor_cursor,
    evaluate_graphiti_changes,
    graphiti_change_sensor,
    graphiti_change_shadow_sensor,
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


def test_delete_preserves_partition_but_does_not_submit_run():
    result = evaluate_graphiti_changes(
        source=_source(_event(operation="delete")), cursor=None, shadow=False
    )
    assert isinstance(result, SensorResult)
    assert result.run_requests == []
    assert result.dynamic_partitions_requests[0].partition_keys == ["v1:2:3"]


def test_shadow_has_independent_cursor_but_no_side_effect_requests():
    result = evaluate_graphiti_changes(source=_source(_event()), cursor=None, shadow=True)
    assert isinstance(result, SensorResult)
    assert result.cursor == encode_sensor_cursor(1)
    assert result.run_requests == []
    assert result.dynamic_partitions_requests == []


def test_retry_generation_changes_run_key_but_duplicate_update_does_not():
    result = evaluate_graphiti_changes(
        source=_source(
            _event(1),
            _event(2),
            _event(3, operation="retry", generation=1),
        ),
        cursor=None,
        shadow=False,
    )
    keys = [request.run_key for request in result.run_requests]
    assert len(keys) == 2
    assert keys[0].endswith(":retry:0")
    assert keys[1].endswith(":retry:1")


def test_cursor_resumes_strictly_after_last_event_and_orders_events():
    source = _source(_event(3, version="c"), _event(2, version="b"), _event(1, version="a"))
    result = evaluate_graphiti_changes(
        source=source, cursor=encode_sensor_cursor(1), shadow=False
    )
    assert [request.tags["graphiti/event_id"] for request in result.run_requests] == ["2", "3"]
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


@pytest.mark.parametrize(
    ("sensor_def", "trigger_mode"),
    [
        (graphiti_change_shadow_sensor, "sensor-shadow"),
        (graphiti_change_sensor, "sensor"),
    ],
)
def test_sensor_tick_requires_native_partition_flag(
    monkeypatch, sensor_def, trigger_mode
):
    monkeypatch.setattr(
        "dagster_pipeline.graphiti_sensors.get_settings",
        lambda: SimpleNamespace(
            graphiti_trigger_mode=trigger_mode,
            graphiti_native_partitions_enabled=False,
            graphiti_sensor_batch_size=100,
        ),
    )
    context = build_sensor_context(
        resources={"graphiti_change_event_source": _source(_event())}
    )

    result = sensor_def.evaluate_tick(context)

    assert result.skip_message == "GRAPHITI_NATIVE_PARTITIONS_ENABLED is false"
