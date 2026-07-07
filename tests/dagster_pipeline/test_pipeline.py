# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

from __future__ import annotations

from dagster import materialize

from dagster_pipeline.assets import index_summary, raw_chapters, window_index
from dagster_pipeline.definitions import defs
from dagster_pipeline.jobs import (
    full_index_job,
    index_only_job,
    nightly_index_schedule,
)
from dagster_pipeline.resources import (
    InMemoryChapterSource,
    InMemoryIOManager,
    SessionFactoryChapterSource,
    make_session_factory,
)

# Text long enough for the indexing tokenizer to surface candidates; window
# index output may be empty on short prose (the builder targets full novels),
# which is a legitimate asset result — these tests assert orchestration
# behavior, not the indexing algorithm.
SAMPLE_CHAPTERS = [
    "林浩走进了那座古老的图书馆。图书馆里弥漫着陈旧书卷的气息。",
    "苏婉在图书馆等待林浩。她手里拿着一把铜钥匙。",
]


def _resources(texts: list[str]) -> dict:
    InMemoryIOManager.store = {}
    return {
        "chapter_source": InMemoryChapterSource(chapters=texts),
        "io_manager": InMemoryIOManager(store={}),
    }


# --- Asset lineage & computation -------------------------------------------


def test_full_lineage_materializes_all_assets():
    result = materialize(
        [raw_chapters, window_index, index_summary],
        resources=_resources(SAMPLE_CHAPTERS),
    )
    assert result.success

    window_output = result.output_for_node("window_index")
    assert window_output["language"] == "zh"
    assert window_output["candidate_count"] >= 1

    # Downstream asset depends on upstream (lineage): summary projects fields
    # that only exist in window_index's output.
    summary_output = result.output_for_node("index_summary")
    assert summary_output["language"] == window_output["language"]


def test_window_index_summary_shape_matches_window_index():
    result = materialize(
        [raw_chapters, window_index, index_summary],
        resources=_resources(SAMPLE_CHAPTERS),
    )
    summary = result.output_for_node("index_summary")
    assert set(summary.keys()) == {
        "language",
        "entity_window_count",
        "cooccurrence_pair_count",
        "top_terms",
    }


# --- Resource injection -----------------------------------------------------


def test_empty_chapter_source_yields_zero_candidates():
    result = materialize(
        [raw_chapters, window_index],
        resources=_resources([]),
    )
    assert result.success
    assert result.output_for_node("raw_chapters") == []
    window_output = result.output_for_node("window_index")
    assert window_output["candidate_count"] == 0


def test_chapter_source_skips_blank_chapters():
    texts = ["   \n\t", "", "苏婉带着铜钥匙来到密室。"]
    result = materialize(
        [raw_chapters],
        resources=_resources(texts),
    )
    chapters = result.output_for_node("raw_chapters")
    assert len(chapters) == 1
    assert "铜钥匙" in chapters[0].text


def test_session_factory_chapter_source_reads_from_sqlalchemy():
    """The DB-backed source mirrors DerivedAssetJobAdapter's session_factory
    contract; verify it loads chapters persisted via the app's own models.

    Calls ``.load()`` directly rather than through ``materialize`` because
    Dagster serializes resource config for run records and a live
    ``sessionmaker`` is not serializable — in production this source is bound
    at the Definitions boundary where the session_factory is fixed.
    """
    from sqlalchemy import StaticPool, create_engine
    from sqlalchemy.orm import sessionmaker

    from app.database import Base
    from app.models import Chapter, Novel

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    novel = Novel(title="T", author="A", file_path="/tmp/t.txt")
    db.add(novel)
    db.commit()
    db.refresh(novel)
    novel_id = novel.id  # capture before session close
    db.add(
        Chapter(
            novel_id=novel_id,
            chapter_number=1,
            title="One",
            content="林浩在图书馆遇见苏婉。",
        )
    )
    db.commit()
    db.close()

    source = SessionFactoryChapterSource(
        session_factory=make_session_factory(engine),
        novel_id=novel_id,
    )
    chapters = source.load()
    assert len(chapters) == 1
    assert "林浩" in chapters[0].text

    Base.metadata.drop_all(bind=engine)


# --- IOManager persistence --------------------------------------------------


def test_in_memory_io_manager_persists_every_asset_output():
    InMemoryIOManager.store = {}
    materialize(
        [raw_chapters, window_index, index_summary],
        resources=_resources(SAMPLE_CHAPTERS),
    )
    assert set(InMemoryIOManager.store.keys()) == {
        "raw_chapters",
        "window_index",
        "index_summary",
    }


def test_in_memory_io_manager_load_input_links_downstream():
    """window_index consumes raw_chapters via the IOManager's load_input;
    breaking that path would sever the lineage. Verify end-to-end success."""
    result = materialize(
        [raw_chapters, window_index],
        resources=_resources(SAMPLE_CHAPTERS),
    )
    assert result.success
    # raw_chapters was stored then loaded by window_index
    assert "raw_chapters" in InMemoryIOManager.store


# --- Jobs & schedule --------------------------------------------------------


def _job_asset_keys(job_name: str) -> set[str]:
    repo = defs.get_repository_def()
    job = next(j for j in repo.get_all_jobs() if j.name == job_name)
    return {k.to_user_string() for k in job.asset_layer.selected_asset_keys}


def test_full_index_job_selects_all_three_assets():
    assert _job_asset_keys("full_index_job") == {
        "raw_chapters",
        "window_index",
        "index_summary",
    }


def test_index_only_job_excludes_summary():
    assert _job_asset_keys("index_only_job") == {"raw_chapters", "window_index"}


def test_nightly_schedule_targets_full_job():
    assert nightly_index_schedule.job == full_index_job
    # non-trivial cron, off the :00 mark per convention
    assert nightly_index_schedule.cron_schedule == "17 2 * * *"


# --- Definitions integrity --------------------------------------------------


def test_definitions_register_assets_jobs_schedules():
    graph_keys = {
        ak.to_user_string() for ak in defs.resolve_asset_graph().get_all_asset_keys()
    }
    assert graph_keys == {"raw_chapters", "window_index", "index_summary"}

    repo = defs.get_repository_def()
    job_names = {j.name for j in repo.get_all_jobs()}
    assert {"full_index_job", "index_only_job"}.issubset(job_names)
    assert "graphiti_ingest_job" not in job_names
    assert "graphiti_prepare_job" not in job_names

    assert set(defs.resources.keys()) == {"chapter_source", "io_manager"}

    schedule_names = {s.name for s in repo.schedule_defs}
    assert "nightly_index_schedule" in schedule_names


# --- Failure handling -------------------------------------------------------


def test_asset_failure_fails_run(monkeypatch):
    import dagster_pipeline.assets as assets_mod

    def _boom(*args, **kwargs):
        raise RuntimeError("indexing exploded")

    monkeypatch.setattr(assets_mod, "build_window_index_artifacts", _boom)
    result = materialize(
        [raw_chapters, window_index],
        resources=_resources(SAMPLE_CHAPTERS),
        raise_on_error=False,
    )
    assert not result.success
