"""Unit tests for per-novel Graphiti run gate (schema v2)."""

from __future__ import annotations

import json

from dagster_pipeline.graphiti_run_gate import (
    GATE_SCHEMA_VERSION,
    block_novel,
    clear_novel_gate,
    get_novel_gate,
    is_novel_blocked,
    skip_reason_for_novel,
)


def test_block_and_clear_independent_per_novel(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    assert not is_novel_blocked(1)
    assert not is_novel_blocked(2)

    block_novel(1, run_id="r1", job_kind="ingest", chapter_number=3)
    assert is_novel_blocked(1)
    assert not is_novel_blocked(2)

    gate = get_novel_gate(1)
    assert gate is not None
    assert gate["run_id"] == "r1"
    assert gate["job_kind"] == "ingest"
    assert gate["chapter_number"] == 3

    block_novel(2, run_id="r2", job_kind="delete", chapter_number=1)
    assert is_novel_blocked(1) and is_novel_blocked(2)

    assert clear_novel_gate(1) is True
    assert not is_novel_blocked(1)
    assert is_novel_blocked(2)
    assert clear_novel_gate(2) is True
    assert not is_novel_blocked(2)
    assert clear_novel_gate(2) is False


def test_corrupt_json_fail_open(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    from dagster_pipeline.graphiti_run_gate import _gate_path

    path = _gate_path()
    path.write_text("{not-json", encoding="utf-8")
    assert not is_novel_blocked(9)
    assert get_novel_gate(9) is None


def test_skip_reason_and_schema_written(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path))
    block_novel(5, run_id="rx", job_kind="ingest", chapter_number=2, message="halted")
    msg = skip_reason_for_novel(5)
    assert "novel_id=5" in msg
    assert "rx" in msg
    from dagster_pipeline.graphiti_run_gate import _gate_path

    data = json.loads(_gate_path().read_text(encoding="utf-8"))
    assert data["schema_version"] == GATE_SCHEMA_VERSION
    assert "5" in data["blocked_novels"]
