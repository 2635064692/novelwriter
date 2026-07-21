from __future__ import annotations

from dagster import SensorResult, SkipReason

from dagster_pipeline.graphiti_run_gate import (
    block_after_failure,
    clear_gate,
    is_blocked,
    read_gate,
)
from dagster_pipeline.graphiti_sensors import (
    encode_sensor_cursor,
    evaluate_graphiti_changes,
)


def _source(*records):
    from dagster_pipeline.graphiti_sensors import InMemoryGraphitiChangeEventSource

    return InMemoryGraphitiChangeEventSource(records=list(records))


def _event(event_id=1, operation="update", version="v", generation=0, chapter=3, novel=2):
    return {
        "event_id": event_id,
        "novel_id": novel,
        "chapter_number": chapter,
        "operation": operation,
        "source_trigger_version": version,
        "retry_generation": generation,
    }


def test_gate_block_and_clear(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    assert not is_blocked()
    block_after_failure(run_id="r1", novel_id=5, chapter_number=2)
    g = read_gate()
    assert g is not None
    assert g["run_id"] == "r1"
    assert is_blocked()
    assert clear_gate() is True
    assert not is_blocked()


def test_failure_gate_blocks_sensor_evaluation(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    block_after_failure(run_id="failed-run", novel_id=1, chapter_number=1)
    result = evaluate_graphiti_changes(
        source=_source(_event()),
        cursor=None,
        shadow=False,
        respect_failure_gate=True,
    )
    assert isinstance(result, SkipReason)
    assert "halted" in (result.skip_message or "").lower() or "hard failure" in (
        result.skip_message or ""
    ).lower()


def test_serial_submit_emits_one_request_and_holds_cursor():
    result = evaluate_graphiti_changes(
        source=_source(
            _event(1, chapter=1, version="a"),
            _event(2, chapter=2, version="b"),
            _event(3, chapter=3, version="c"),
        ),
        cursor=None,
        shadow=False,
        serial_submit=True,
    )
    assert isinstance(result, SensorResult)
    assert len(result.run_requests) == 1
    assert result.run_requests[0].partition_key == "v1:2:1"
    assert result.cursor == encode_sensor_cursor(1)

    result2 = evaluate_graphiti_changes(
        source=_source(
            _event(1, chapter=1, version="a"),
            _event(2, chapter=2, version="b"),
            _event(3, chapter=3, version="c"),
        ),
        cursor=result.cursor,
        shadow=False,
        serial_submit=True,
    )
    assert isinstance(result2, SensorResult)
    assert len(result2.run_requests) == 1
    assert result2.run_requests[0].partition_key == "v1:2:2"
    assert result2.cursor == encode_sensor_cursor(2)


def test_batch_mode_still_emits_all_partitions():
    result = evaluate_graphiti_changes(
        source=_source(
            _event(1, chapter=1, version="a"),
            _event(2, chapter=2, version="b"),
        ),
        cursor=None,
        shadow=False,
        serial_submit=False,
    )
    assert isinstance(result, SensorResult)
    assert len(result.run_requests) == 2
    assert result.cursor == encode_sensor_cursor(2)
