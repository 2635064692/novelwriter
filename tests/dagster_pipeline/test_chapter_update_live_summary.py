from __future__ import annotations

from contextlib import contextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import desc
from sqlalchemy.orm import sessionmaker

from app.core.derived_assets import DERIVED_ASSET_KIND_GRAPHITI
from app.core.graphiti.checkpoints import (
    CHAPTER_GRAPH_PAYLOAD,
    CHAPTER_SUMMARY_PAYLOAD,
    GRAPHITI_EPISODE_REQUESTS,
    GRAPHITI_INGEST_RESULT,
    GRAPHITI_INGEST_STATUS,
    GRAPHITI_SOURCE_CHAPTERS,
)
from app.core.graphiti.lifecycle import graph_group_id, run_graphiti_ingest_for_pending
from app.database import get_db
from app.config import reload_settings
from app.testing.demo_database import (
    create_demo_test_engine,
    disposable_demo_test_db,
    get_demo_chapter,
    get_demo_novel,
    get_demo_user,
)
from app.models import DerivedAssetJob, PipelineAssetCheckpoint
from app.core.dagster_runtime import get_dagster_instance
from app.core.graphiti.service import GraphitiService

pytestmark = pytest.mark.network


def _have_live_summary_config() -> bool:
    settings = reload_settings()
    return bool(
        settings.graphiti_api_key
        and settings.graphiti_api_base_url
        and settings.graphiti_llm_model
        and settings.graphiti_neo4j_url
        and settings.graphiti_neo4j_user
        and settings.graphiti_neo4j_password
    )


if not _have_live_summary_config():
    pytest.skip(
        "missing live Graphiti summary config (graphiti_api_key/base_url/model)",
        allow_module_level=True,
    )


@contextmanager
def _client(tmp_path):
    from app.api import novels as novels_api

    with disposable_demo_test_db(
        parent=tmp_path,
        filename="chapter-update-live-summary.db",
    ) as db_path:
        engine = create_demo_test_engine(db_path)
        TestingSessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=engine,
        )
        db = TestingSessionLocal()
        test_app = FastAPI()
        test_app.include_router(novels_api.router)

        def override_db():
            try:
                yield db
            finally:
                pass

        user = get_demo_user(db)
        test_app.dependency_overrides[get_db] = override_db
        test_app.dependency_overrides[
            novels_api.get_current_user_or_default
        ] = lambda: user
        try:
            with TestClient(test_app) as client:
                yield client, db, novels_api, engine, TestingSessionLocal
        finally:
            db.close()
            engine.dispose()


def test_update_chapter_runs_full_graphiti_chain_and_persists_everything(
    monkeypatch,
    tmp_path,
):
    with _client(tmp_path) as (client, db, novels_api, _engine, TestingSessionLocal):
        novel = get_demo_novel(db)
        chapter = get_demo_chapter(
            db,
            novel_id=novel.id,
            chapter_number=26,
        )
        original_content = chapter.content
        new_content = original_content + "\n\n孙悟空向观音求取甘泉，准备回去救活人参果树。"

        captured_schedule: list[tuple[tuple, dict]] = []

        def _capture_schedule(*args, **kwargs):
            captured_schedule.append((args, kwargs))

        monkeypatch.setattr(novels_api, "_schedule_graphiti_ingest", _capture_schedule)

        resp = client.put(
            f"/api/novels/{novel.id}/chapters/26",
            json={
                "title": chapter.title,
                "content": new_content,
            },
        )
        assert resp.status_code == 200
        assert len(captured_schedule) == 1
        assert captured_schedule[0][1]["novel_id"] == novel.id
        assert captured_schedule[0][1]["chapter_number"] == 26

        db.refresh(chapter)
        assert chapter.title == "孙悟空三岛求方 观世音甘泉活树"
        assert chapter.content == new_content
        assert chapter.graph_status == "stale"
        assert chapter.graph_ready is False

        job = (
            db.query(DerivedAssetJob)
            .filter(
                DerivedAssetJob.novel_id == novel.id,
                DerivedAssetJob.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
                DerivedAssetJob.chapter_number == 26,
            )
            .order_by(desc(DerivedAssetJob.id))
            .first()
        )
        assert job is not None
        queued_revision = job.target_revision
        assert queued_revision >= 1
        assert job.status in {"queued", "running", "completed"}

        session_factory = TestingSessionLocal
        run_graphiti_ingest_for_pending(
            novel.id,
            session_factory=session_factory,
            chapter_number=26,
        )

        db.expire_all()
        chapter = get_demo_chapter(
            db,
            novel_id=novel.id,
            chapter_number=26,
        )
        assert chapter.title == "孙悟空三岛求方 观世音甘泉活树"
        assert chapter.content == new_content
        assert chapter.summary is not None
        assert chapter.summary.strip()
        assert "章节回顾卡" in chapter.summary
        assert "观音" in chapter.summary or "观世音" in chapter.summary
        assert chapter.graph_status == "fresh"
        assert chapter.graph_ready is True
        assert chapter.graph_error is None

        job = (
            db.query(DerivedAssetJob)
            .filter(DerivedAssetJob.id == job.id)
            .first()
        )
        assert job is not None
        assert job.status == "completed"
        assert job.completed_revision == queued_revision + 1
        assert job.dagster_run_id
        assert job.result["ingested"] == [26]
        assert job.result["failed"] == []
        assert "skipped_assets" in job.result
        assert "resume_from_asset" in job.result

        checkpoints = (
            db.query(PipelineAssetCheckpoint)
            .filter(
                PipelineAssetCheckpoint.novel_id == novel.id,
                PipelineAssetCheckpoint.chapter_number == 26,
                PipelineAssetCheckpoint.asset_kind == DERIVED_ASSET_KIND_GRAPHITI,
            )
            .order_by(PipelineAssetCheckpoint.id.asc())
            .all()
        )
        checkpoint_keys = {row.dagster_asset_key: row for row in checkpoints}
        assert set(checkpoint_keys) >= {
            GRAPHITI_SOURCE_CHAPTERS,
            CHAPTER_SUMMARY_PAYLOAD,
            GRAPHITI_EPISODE_REQUESTS,
            CHAPTER_GRAPH_PAYLOAD,
            GRAPHITI_INGEST_RESULT,
            GRAPHITI_INGEST_STATUS,
        }
        assert all(row.status == "completed" for row in checkpoint_keys.values())
        assert checkpoint_keys[CHAPTER_SUMMARY_PAYLOAD].output_id is not None
        assert checkpoint_keys[CHAPTER_GRAPH_PAYLOAD].output_id is not None

        instance = get_dagster_instance()
        connection = instance.get_records_for_run(job.dagster_run_id, ascending=True)
        records = getattr(connection, "records", [])
        assert records, "Dagster event log should contain the live ingest run"

        group = graph_group_id(novel.id)
        assert group == f"novel_{novel.id}"
        service = GraphitiService()
        awaitable = None
        episodes = None
        try:
            import asyncio

            awaitable = service.initialize()
            asyncio.run(awaitable)
            episodes = asyncio.run(
                service.search_chapter_in_graph(
                    novel_code=group,
                    chapter_name="26",
                )
            )
            assert episodes, "Neo4j should contain the ingested chapter episode"
            node = episodes[0]["a"]
            assert node["group_id"] == group
            assert node["name"] == "26"
        finally:
            if service._graphiti is not None:
                import asyncio

                asyncio.run(service.close())
