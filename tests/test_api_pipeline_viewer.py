"""Unit tests for pipeline viewer API helpers (events filter, outputs, gate)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.api import pipeline as pipeline_api
from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.change_events import source_trigger_version_for_chapter
from app.core.graphiti.output_protocol import GRAPHITI_INGEST_ASSET_KEYS
from app.database import Base
from app.models import Chapter, Novel, PipelineAssetOutput, User


def _session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _seed(db):
    user = User(username="u", hashed_password="x")
    db.add(user)
    db.flush()
    novel = Novel(title="N", author="A", file_path="/tmp/n.txt", owner_id=user.id)
    db.add(novel)
    db.flush()
    chapter = Chapter(
        novel_id=novel.id,
        chapter_number=1,
        title="T",
        content="body",
    )
    db.add(chapter)
    db.commit()
    return user, novel, chapter


def test_is_essential_event_filters():
    assert pipeline_api._is_essential_event({"type": "STEP_SUCCESS"}) is True
    assert pipeline_api._is_essential_event({"type": "ENGINE_EVENT"}) is False
    assert pipeline_api._is_essential_event({"type": "LOG", "level": "ERROR"}) is True
    assert pipeline_api._is_essential_event({"type": "LOG", "level": "DEBUG"}) is False
    assert pipeline_api._is_essential_event({"type": "error"}) is True


def test_truncate_payload_flags_large_json():
    big = {"data": "x" * (300 * 1024)}
    payload, truncated, total = pipeline_api._truncate_payload(big, full=False)
    assert truncated is True
    assert total is not None and total > pipeline_api._OUTPUT_PREVIEW_MAX_BYTES
    assert isinstance(payload, str)

    full_payload, truncated2, _ = pipeline_api._truncate_payload(big, full=True)
    assert truncated2 is False
    assert full_payload == big


def test_load_output_payload_by_id_and_query():
    db = _session()
    _, novel, chapter = _seed(db)
    version = source_trigger_version_for_chapter(chapter)
    row = PipelineAssetOutput(
        novel_id=novel.id,
        asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
        chapter_number=1,
        dagster_asset_key=GRAPHITI_INGEST_ASSET_KEYS[0],
        input_fingerprint=version,
        partition_key=f"v1:{novel.id}:1",
        data_version=version,
        payload_json={"hello": "world"},
        payload_hash="h",
    )
    db.add(row)
    db.commit()

    by_id = pipeline_api.load_output_payload(db, output_id=row.id)
    assert by_id is not None and by_id.id == row.id

    by_q = pipeline_api.load_output_payload(
        db,
        novel_id=novel.id,
        chapter_number=1,
        asset_key=GRAPHITI_INGEST_ASSET_KEYS[0],
    )
    assert by_q is not None and by_q.id == row.id

    dto = pipeline_api._output_row_to_dto(row, full=False)
    assert dto["payload"] == {"hello": "world"}
    assert dto["truncated"] is False


def test_trigger_run_rejects_all_completed(monkeypatch):
    db = _session()
    user, novel, chapter = _seed(db)
    version = source_trigger_version_for_chapter(chapter)
    for key in GRAPHITI_INGEST_ASSET_KEYS:
        db.add(
            PipelineAssetOutput(
                novel_id=novel.id,
                asset_kind=DERIVED_ASSET_KIND_GRAPHITI,
                chapter_number=1,
                dagster_asset_key=key,
                input_fingerprint=version + key,
                partition_key=f"v1:{novel.id}:1",
                data_version=version,
                payload_json={},
                payload_hash="h",
            )
        )
    db.commit()

    monkeypatch.setattr(pipeline_api, "get_dagster_instance", lambda: None)
    monkeypatch.setattr(
        pipeline_api,
        "get_settings",
        lambda: SimpleNamespace(deploy_mode="selfhost"),
    )

    with pytest.raises(HTTPException) as exc:
        pipeline_api.trigger_run(
            body={
                "asset_kind": "graphiti",
                "novel_id": novel.id,
                "chapter_number": 1,
            },
            db=db,
            current_user=user,
            _llm_config=None,
        )
    assert exc.value.status_code == 409
    assert exc.value.detail["reason_code"] == "RERUN_NOT_ALLOWED"


def test_trigger_run_allows_missing_and_queues(monkeypatch):
    db = _session()
    user, novel, chapter = _seed(db)

    monkeypatch.setattr(pipeline_api, "get_dagster_instance", lambda: None)
    monkeypatch.setattr(
        pipeline_api,
        "get_settings",
        lambda: SimpleNamespace(deploy_mode="selfhost"),
    )

    result = pipeline_api.trigger_run(
        body={
            "asset_kind": "graphiti",
            "novel_id": novel.id,
            "chapter_number": chapter.chapter_number,
        },
        db=db,
        current_user=user,
        _llm_config=None,
    )
    assert result["status"] == "queued"
    assert result["allowed"] is True
    assert result["event_id"] is not None


def test_trigger_run_rejects_force(monkeypatch):
    db = _session()
    user, novel, chapter = _seed(db)
    monkeypatch.setattr(
        pipeline_api,
        "get_settings",
        lambda: SimpleNamespace(deploy_mode="selfhost"),
    )
    with pytest.raises(HTTPException) as exc:
        pipeline_api.trigger_run(
            body={
                "asset_kind": "graphiti",
                "novel_id": novel.id,
                "chapter_number": chapter.chapter_number,
                "force": True,
            },
            db=db,
            current_user=user,
            _llm_config=None,
        )
    assert exc.value.status_code == 400


def test_get_run_events_respects_verbose(monkeypatch):
    records = []
    for etype in ("STEP_SUCCESS", "ENGINE_EVENT", "LOG"):
        level = "DEBUG" if etype == "LOG" else None
        entry = SimpleNamespace(
            dagster_event=SimpleNamespace(
                event_type_value=etype if etype != "LOG" else None,
                step_key="s",
                asset_key=None,
                asset_materialization=None,
                asset_observation=None,
            )
            if etype != "LOG"
            else None,
            user_message="m",
            message="m",
            level=level,
        )
        if etype == "LOG":
            # LOG path: no dagster_event → type LOG
            entry = SimpleNamespace(
                dagster_event=None,
                user_message="debug",
                message="debug",
                level="DEBUG",
            )
        records.append(SimpleNamespace(event_log_entry=entry, timestamp=1.0))

    # Fix STEP_SUCCESS record properly
    records[0] = SimpleNamespace(
        event_log_entry=SimpleNamespace(
            dagster_event=SimpleNamespace(
                event_type_value="STEP_SUCCESS",
                step_key="s",
                asset_key=None,
                asset_materialization=None,
                asset_observation=None,
            ),
            user_message="ok",
            message="ok",
            level=None,
        ),
        timestamp=1.0,
    )

    instance = SimpleNamespace(
        get_records_for_run=lambda *a, **k: SimpleNamespace(records=records)
    )
    monkeypatch.setattr(pipeline_api, "get_dagster_instance", lambda: instance)

    def _collect_stream(response) -> str:
        iterator = response.body_iterator
        chunks: list[bytes] = []
        # Starlette may expose sync or async iterators depending on version.
        try:
            for chunk in iterator:
                chunks.append(chunk if isinstance(chunk, bytes) else str(chunk).encode())
        except TypeError:
            import asyncio

            async def _drain():
                out: list[bytes] = []
                async for chunk in iterator:
                    out.append(chunk if isinstance(chunk, bytes) else str(chunk).encode())
                return out

            chunks = asyncio.get_event_loop().run_until_complete(_drain())
        return b"".join(chunks).decode()

    resp = pipeline_api.get_run_events(
        run_id="r1",
        verbose=False,
        db=MagicMock(),
        current_user=MagicMock(),
    )
    body = _collect_stream(resp)
    lines = [ln for ln in body.strip().split("\n") if ln]
    assert len(lines) == 1
    assert "STEP_SUCCESS" in lines[0]

    resp_v = pipeline_api.get_run_events(
        run_id="r1",
        verbose=True,
        db=MagicMock(),
        current_user=MagicMock(),
    )
    body_v = _collect_stream(resp_v)
    lines_v = [ln for ln in body_v.strip().split("\n") if ln]
    assert len(lines_v) >= 2
