"""Tests for latest-chapter ingest continue gate and graphiti_halt payload."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import StaticPool, create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.models import Chapter, Novel, User
from app.core.graphiti.continue_gate import (
    REASON_CODE_LATEST_INGEST_HALTED,
    assert_continue_allowed,
    graphiti_halt_payload,
)
from dagster_pipeline.graphiti_run_gate import block_novel, clear_novel_gate


engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="function")
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DAGSTER_HOME", str(tmp_path / "dagster_home"))
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        clear_novel_gate(1)
        clear_novel_gate(2)


@pytest.fixture
def novel(db):
    n = Novel(title="gate-novel", author="t", file_path="/tmp/g.txt", total_chapters=2)
    db.add(n)
    db.commit()
    db.refresh(n)
    db.add_all(
        [
            Chapter(novel_id=n.id, chapter_number=1, title="c1", content="a"),
            Chapter(novel_id=n.id, chapter_number=2, title="c2", content="b"),
        ]
    )
    db.commit()
    return n


@pytest.fixture
def client(db, monkeypatch):
    from app.api import novels

    test_app = FastAPI()
    test_app.include_router(novels.router)

    def override_get_db():
        try:
            yield db
        finally:
            pass

    test_app.dependency_overrides[get_db] = override_get_db

    from app.core.auth import get_current_user_or_default, check_generation_quota

    fake_user = User(
        id=1,
        username="t",
        hashed_password="x",
        role="admin",
        is_active=True,
        generation_quota=999,
        feedback_submitted=False,
    )
    test_app.dependency_overrides[get_current_user_or_default] = lambda: fake_user
    test_app.dependency_overrides[check_generation_quota] = lambda: fake_user

    async def fake_generate(prompt: str, system_prompt: str = "", max_tokens: int = 0, **kwargs) -> str:
        return "ok"

    import app.core.generator as generator_mod

    monkeypatch.setattr(generator_mod.ai_client, "generate", fake_generate)

    with TestClient(test_app) as c:
        yield c
    test_app.dependency_overrides.clear()


class TestAssertContinueAllowed:
    def test_no_gate_allows(self, db, novel):
        assert_continue_allowed(db, novel.id)

    def test_latest_ingest_blocks(self, db, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="ingest",
            chapter_number=2,
            message="failed",
        )
        with pytest.raises(HTTPException) as exc_info:
            assert_continue_allowed(db, novel.id)
        assert exc_info.value.status_code == 409
        detail = exc_info.value.detail
        assert detail["reason_code"] == REASON_CODE_LATEST_INGEST_HALTED
        assert detail["requires_manual_retry"] is True
        assert detail["chapter_number"] == 2

    def test_old_chapter_ingest_allows(self, db, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="ingest",
            chapter_number=1,
        )
        assert_continue_allowed(db, novel.id)

    def test_delete_gate_allows_continue(self, db, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="delete",
            chapter_number=2,
        )
        assert_continue_allowed(db, novel.id)


class TestGraphitiHaltPayload:
    def test_none_without_gate(self, db, novel):
        assert graphiti_halt_payload(db, novel.id) is None

    def test_latest_ingest_blocks_continue_flag(self, db, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="ingest",
            chapter_number=2,
            message="hard fail",
        )
        payload = graphiti_halt_payload(db, novel.id)
        assert payload is not None
        assert payload["blocked"] is True
        assert payload["blocks_continue"] is True
        assert payload["requires_manual_retry"] is True
        assert payload["job_kind"] == "ingest"
        assert payload["chapter_number"] == 2

    def test_delete_halt_does_not_block_continue_flag(self, db, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="delete",
            chapter_number=2,
        )
        payload = graphiti_halt_payload(db, novel.id)
        assert payload is not None
        assert payload["blocked"] is True
        assert payload["blocks_continue"] is False


class TestContinueEndpointGate:
    def test_continue_409_when_latest_ingest_halted(self, client, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="ingest",
            chapter_number=2,
        )
        resp = client.post(
            f"/api/novels/{novel.id}/continue",
            json={"num_versions": 1, "context_chapters": 1},
        )
        assert resp.status_code == 409
        body = resp.json()
        detail = body.get("detail") or body
        assert detail["reason_code"] == REASON_CODE_LATEST_INGEST_HALTED
        assert detail["requires_manual_retry"] is True

    def test_continue_ok_when_delete_halted(self, client, novel, monkeypatch):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="delete",
            chapter_number=2,
        )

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

        monkeypatch.setattr(
            "app.api.novels._prepare_continuation_context",
            fake_prepare,
        )
        resp = client.post(
            f"/api/novels/{novel.id}/continue",
            json={"num_versions": 1, "context_chapters": 1},
        )
        assert resp.status_code == 200

    def test_get_novel_exposes_graphiti_halt(self, client, novel):
        block_novel(
            novel.id,
            run_id="r1",
            job_kind="ingest",
            chapter_number=2,
            message="need retry",
        )
        resp = client.get(f"/api/novels/{novel.id}")
        assert resp.status_code == 200
        halt = resp.json().get("graphiti_halt")
        assert halt is not None
        assert halt["blocks_continue"] is True
        assert halt["chapter_number"] == 2
        assert halt["requires_manual_retry"] is True
