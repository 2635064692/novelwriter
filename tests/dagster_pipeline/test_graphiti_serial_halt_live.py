"""Live acceptance for per-novel serial slots, halt gate, continue 409, manual clear.

Covers (logic/API live):
  parallel emit, serial slot, ingest|delete slots, blocked skip, gate file,
  continue 409 rules, manual retry clear, HTTP halt, failure-path block_novel,
  active-slot hold, C2 multi-page scan, RetryPolicy + failure sensor registration.

Real: temp SQLite outbox, SessionFactory source, DAGSTER_HOME gate file.
Not covered: daemon submit_run, real job process, max_concurrent execution, FE E2E.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from dagster import DagsterRunStatus, SensorResult, SkipReason
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.auth import check_generation_quota, get_current_user_or_default
from app.core.graphiti.change_events import record_chapter_change, record_manual_retry
from app.core.graphiti.continue_gate import (
    REASON_CODE_LATEST_INGEST_HALTED,
    assert_continue_allowed,
    graphiti_halt_payload,
)
from app.database import Base, get_db
from app.models import Chapter, Novel, User
from dagster_pipeline.graphiti_partitions import encode_graphiti_partition_key
from dagster_pipeline.graphiti_run_gate import (
    block_novel,
    clear_novel_gate,
    get_novel_gate,
    is_novel_blocked,
)
from dagster_pipeline.graphiti_sensors import (
    SessionFactoryGraphitiChangeEventSource,
    _block_from_failed_run,
    decode_sensor_cursor,
    evaluate_graphiti_changes,
)


@pytest.fixture
def live_env(tmp_path, monkeypatch):
    dagster_home = tmp_path / "dagster_home"
    dagster_home.mkdir()
    monkeypatch.setenv("DAGSTER_HOME", str(dagster_home))

    db_path = tmp_path / "serial-halt-live.db"
    engine = create_engine(f"sqlite:///{db_path}")
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    session = factory()

    source = SessionFactoryGraphitiChangeEventSource()
    source._session_factory = factory

    try:
        yield {
            "db": session,
            "factory": factory,
            "source": source,
            "dagster_home": str(dagster_home),
        }
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _novel_with_chapters(db, *, title: str, chapters: int = 2) -> Novel:
    n = Novel(title=title, author="live", file_path=f"/tmp/{title}.txt", total_chapters=chapters)
    db.add(n)
    db.commit()
    db.refresh(n)
    for i in range(1, chapters + 1):
        db.add(
            Chapter(
                novel_id=n.id,
                chapter_number=i,
                title=f"c{i}",
                content=f"body {title} {i}",
            )
        )
    db.commit()
    return n


def _chapter(db, novel_id: int, number: int) -> Chapter:
    return (
        db.query(Chapter)
        .filter(Chapter.novel_id == novel_id, Chapter.chapter_number == number)
        .one()
    )


def _eval(source, **kwargs):
    return evaluate_graphiti_changes(
        source=source,
        cursor=None,
        shadow=False,
        respect_failure_gate=True,
        enforce_serial_slots=True,
        instance=None,
        **kwargs,
    )


def test_live_two_novels_parallel_emit(live_env):
    db = live_env["db"]
    source = live_env["source"]
    a = _novel_with_chapters(db, title="novel-a")
    b = _novel_with_chapters(db, title="novel-b")
    record_chapter_change(db, operation="update", chapter=_chapter(db, a.id, 2))
    record_chapter_change(db, operation="update", chapter=_chapter(db, b.id, 2))
    db.commit()

    result = _eval(source)
    assert isinstance(result, SensorResult)
    novels = {int(r.tags["novwr/novel_id"]) for r in result.run_requests}
    assert novels == {a.id, b.id}
    assert all(r.job_name == "graphiti_ingest_job" for r in result.run_requests)


def test_live_same_novel_serial_one_slot(live_env):
    db = live_env["db"]
    source = live_env["source"]
    n = _novel_with_chapters(db, title="serial-one", chapters=3)
    # Two partitions same novel ingest: ch1 create-like + ch2 update
    record_chapter_change(db, operation="create", chapter=_chapter(db, n.id, 1))
    record_chapter_change(db, operation="update", chapter=_chapter(db, n.id, 2))
    db.commit()

    result = _eval(source)
    assert isinstance(result, SensorResult)
    assert len(result.run_requests) == 1
    assert int(result.run_requests[0].tags["novwr/novel_id"]) == n.id
    # Fair cursor: must not jump past held second partition's first event
    assert result.cursor is not None


def test_live_ingest_and_delete_slots_independent(live_env):
    db = live_env["db"]
    source = live_env["source"]
    n = _novel_with_chapters(db, title="dual-slot")
    record_chapter_change(db, operation="update", chapter=_chapter(db, n.id, 2))
    record_chapter_change(db, operation="delete", chapter=_chapter(db, n.id, 1))
    db.commit()

    result = _eval(source)
    assert isinstance(result, SensorResult)
    jobs = {r.job_name for r in result.run_requests}
    assert jobs == {"graphiti_ingest_job", "graphiti_delete_job"}


def test_live_blocked_novel_skips_other_continues(live_env):
    db = live_env["db"]
    source = live_env["source"]
    home = live_env["dagster_home"]
    a = _novel_with_chapters(db, title="blocked-a")
    b = _novel_with_chapters(db, title="free-b")
    block_novel(
        a.id,
        run_id="live-fail-1",
        job_kind="ingest",
        chapter_number=2,
        message="hard fail",
        dagster_home=home,
    )
    assert is_novel_blocked(a.id, dagster_home=home)

    record_chapter_change(db, operation="update", chapter=_chapter(db, a.id, 2))
    record_chapter_change(db, operation="update", chapter=_chapter(db, b.id, 2))
    db.commit()

    result = _eval(source)
    assert isinstance(result, SensorResult)
    novels = {int(r.tags["novwr/novel_id"]) for r in result.run_requests}
    assert novels == {b.id}
    assert a.id not in novels


def test_live_gate_file_persists_and_isolates_novels(live_env):
    home = live_env["dagster_home"]
    block_novel(10, run_id="r", job_kind="ingest", chapter_number=3, dagster_home=home)
    block_novel(11, run_id="r2", job_kind="delete", chapter_number=1, dagster_home=home)
    assert get_novel_gate(10, dagster_home=home)["chapter_number"] == 3
    assert get_novel_gate(11, dagster_home=home)["job_kind"] == "delete"
    clear_novel_gate(10, dagster_home=home)
    assert get_novel_gate(10, dagster_home=home) is None
    assert is_novel_blocked(11, dagster_home=home)


def test_live_continue_gate_latest_ingest_old_and_delete(live_env):
    db = live_env["db"]
    home = live_env["dagster_home"]
    n = _novel_with_chapters(db, title="continue-gate", chapters=2)

    block_novel(n.id, run_id="r", job_kind="ingest", chapter_number=2, dagster_home=home)
    with pytest.raises(Exception) as ei:
        assert_continue_allowed(db, n.id)
    assert ei.value.status_code == 409
    assert ei.value.detail["reason_code"] == REASON_CODE_LATEST_INGEST_HALTED
    halt = graphiti_halt_payload(db, n.id)
    assert halt is not None and halt["blocks_continue"] is True

    clear_novel_gate(n.id, dagster_home=home)
    block_novel(n.id, run_id="r", job_kind="ingest", chapter_number=1, dagster_home=home)
    assert_continue_allowed(db, n.id)
    assert graphiti_halt_payload(db, n.id)["blocks_continue"] is False

    clear_novel_gate(n.id, dagster_home=home)
    block_novel(n.id, run_id="r", job_kind="delete", chapter_number=2, dagster_home=home)
    assert_continue_allowed(db, n.id)
    assert graphiti_halt_payload(db, n.id)["blocks_continue"] is False


def test_live_manual_retry_clears_gate_and_emits(live_env):
    db = live_env["db"]
    source = live_env["source"]
    home = live_env["dagster_home"]
    n = _novel_with_chapters(db, title="manual-clear")
    ch = _chapter(db, n.id, 2)
    block_novel(
        n.id,
        run_id="failed-run",
        job_kind="ingest",
        chapter_number=2,
        message="need manual",
        dagster_home=home,
    )
    record_chapter_change(db, operation="update", chapter=ch)
    db.commit()
    stuck = _eval(source)
    assert isinstance(stuck, SkipReason) or (
        isinstance(stuck, SensorResult)
        and all(int(r.tags["novwr/novel_id"]) != n.id for r in stuck.run_requests)
    )

    retry = record_manual_retry(db, chapter=ch)
    db.commit()
    assert not is_novel_blocked(n.id, dagster_home=home)
    assert retry.retry_generation >= 1

    result = _eval(source)
    assert isinstance(result, SensorResult)
    assert any(int(r.tags["novwr/novel_id"]) == n.id for r in result.run_requests)
    pk = encode_graphiti_partition_key(n.id, 2)
    assert any(r.partition_key == pk for r in result.run_requests)


def test_live_http_continue_and_novel_halt(live_env, monkeypatch):
    db = live_env["db"]
    home = live_env["dagster_home"]
    n = _novel_with_chapters(db, title="http-continue")
    block_novel(
        n.id,
        run_id="r",
        job_kind="ingest",
        chapter_number=2,
        message="halted",
        dagster_home=home,
    )

    from app.api import novels

    app = FastAPI()
    app.include_router(novels.router)

    def override_db():
        try:
            yield db
        finally:
            pass

    fake_user = User(
        id=1,
        username="live",
        hashed_password="x",
        role="admin",
        is_active=True,
        generation_quota=999,
        feedback_submitted=False,
    )
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user_or_default] = lambda: fake_user
    app.dependency_overrides[check_generation_quota] = lambda: fake_user

    async def fake_generate(prompt: str, system_prompt: str = "", max_tokens: int = 0, **kwargs) -> str:
        return "ok"

    import app.core.generator as generator_mod

    monkeypatch.setattr(generator_mod.ai_client, "generate", fake_generate)

    with TestClient(app) as client:
        r = client.get(f"/api/novels/{n.id}")
        assert r.status_code == 200
        halt = r.json().get("graphiti_halt")
        assert halt and halt["blocks_continue"] is True

        c = client.post(
            f"/api/novels/{n.id}/continue",
            json={"num_versions": 1, "context_chapters": 1},
        )
        assert c.status_code == 409
        detail = c.json().get("detail") or c.json()
        assert detail["reason_code"] == REASON_CODE_LATEST_INGEST_HALTED

        clear_novel_gate(n.id, dagster_home=home)

        def fake_prepare(*args, **kwargs):
            from app.api.novels import _ContinuationContext
            from app.schemas import ContinueDebugSummary

            return _ContinuationContext(
                recent_text="",
                world_context="",
                narrative_summary="",
                narrative_constraints="",
                debug_summary=ContinueDebugSummary(
                    context_chapters=1,
                    injected_systems=[],
                    injected_entities=[],
                    injected_relationships=[],
                    relevant_entity_ids=[],
                    ambiguous_keywords_disabled=[],
                ),
                writer_ctx={},
                effective_context_chapters=1,
                novel_language=None,
            )

        monkeypatch.setattr("app.api.novels._prepare_continuation_context", fake_prepare)
        ok = client.post(
            f"/api/novels/{n.id}/continue",
            json={"num_versions": 1, "context_chapters": 1},
        )
        assert ok.status_code == 200


def test_live_failure_path_writes_gate_and_blocks_continue(live_env):
    """R4: hard-failure path closes novel gate via same helper as failure sensor."""
    db = live_env["db"]
    home = live_env["dagster_home"]
    n = _novel_with_chapters(db, title="fail-sensor", chapters=2)
    ctx = SimpleNamespace(
        dagster_run=SimpleNamespace(
            run_id="live-failed-run-1",
            job_name="graphiti_ingest_job",
            tags={
                "novwr/novel_id": str(n.id),
                "novwr/chapter_number": "2",
                "novwr/job_kind": "ingest",
                "dagster/partition": encode_graphiti_partition_key(n.id, 2),
            },
        ),
        log=SimpleNamespace(
            warning=lambda *a, **k: None,
            error=lambda *a, **k: None,
        ),
    )
    reason = _block_from_failed_run(ctx, default_job_kind="ingest")
    assert isinstance(reason, SkipReason)
    assert is_novel_blocked(n.id, dagster_home=home)
    gate = get_novel_gate(n.id, dagster_home=home)
    assert gate is not None
    assert gate["run_id"] == "live-failed-run-1"
    assert gate["job_kind"] == "ingest"
    assert gate["chapter_number"] == 2

    with pytest.raises(Exception) as ei:
        assert_continue_allowed(db, n.id)
    assert ei.value.status_code == 409
    assert ei.value.detail["reason_code"] == REASON_CODE_LATEST_INGEST_HALTED


def test_live_active_slot_holds_same_novel_emits_other(live_env):
    """R1/R7: active (novel, job_kind) slot blocks second emit for that slot only."""
    db = live_env["db"]
    source = live_env["source"]
    a = _novel_with_chapters(db, title="active-a")
    b = _novel_with_chapters(db, title="active-b")
    record_chapter_change(db, operation="update", chapter=_chapter(db, a.id, 2))
    record_chapter_change(db, operation="update", chapter=_chapter(db, b.id, 2))
    db.commit()

    active_run = SimpleNamespace(
        dagster_run=SimpleNamespace(
            status=DagsterRunStatus.STARTED,
            job_name="graphiti_ingest_job",
            tags={
                "novwr/novel_id": str(a.id),
                "novwr/job_kind": "ingest",
                "novwr/asset_kind": "graphiti",
            },
        )
    )
    instance = SimpleNamespace(get_run_records=lambda limit=50: [active_run])

    result = evaluate_graphiti_changes(
        source=source,
        cursor=None,
        shadow=False,
        respect_failure_gate=True,
        enforce_serial_slots=True,
        instance=instance,
    )
    assert isinstance(result, SensorResult)
    novels = {int(r.tags["novwr/novel_id"]) for r in result.run_requests}
    assert novels == {b.id}
    assert a.id not in novels


def test_live_pages_past_batch_when_head_blocked(live_env):
    """C2/R5: blocked head novel must not starve free novel beyond first page."""
    db = live_env["db"]
    source = live_env["source"]
    home = live_env["dagster_home"]
    blocked = _novel_with_chapters(db, title="head-blocked", chapters=3)
    free = _novel_with_chapters(db, title="tail-free", chapters=2)
    block_novel(
        blocked.id,
        run_id="head-fail",
        job_kind="ingest",
        chapter_number=1,
        dagster_home=home,
    )
    # First page filled by blocked novel partitions; free novel after page boundary.
    for i in range(1, 12):
        ch_num = ((i - 1) % 3) + 1
        ch = _chapter(db, blocked.id, ch_num)
        record_chapter_change(db, operation="update", chapter=ch)
    record_chapter_change(db, operation="update", chapter=_chapter(db, free.id, 2))
    db.commit()

    result = evaluate_graphiti_changes(
        source=source,
        cursor=None,
        shadow=False,
        batch_size=5,
        max_scan_events=50,
        respect_failure_gate=True,
        enforce_serial_slots=True,
        instance=None,
    )
    assert isinstance(result, SensorResult)
    novels = {int(r.tags["novwr/novel_id"]) for r in result.run_requests}
    assert free.id in novels
    assert blocked.id not in novels
    assert decode_sensor_cursor(result.cursor) == 0


def test_live_retry_policy_and_failure_sensor_registered():
    """R3 config + failure sensor wiring (static, no Neo4j)."""
    from dagster_pipeline.graphiti_jobs import graphiti_delete_job, graphiti_ingest_job
    from dagster_pipeline.graphiti_sensors import graphiti_failure_gate_sensor

    assert graphiti_ingest_job.op_retry_policy is not None
    assert graphiti_ingest_job.op_retry_policy.max_retries == 3
    assert graphiti_delete_job.op_retry_policy is not None
    assert graphiti_delete_job.op_retry_policy.max_retries == 3
    assert graphiti_failure_gate_sensor.name == "graphiti_failure_gate_sensor"
