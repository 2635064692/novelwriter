"""Reconstructable production-resource Definitions for the real Live test."""

from __future__ import annotations

import atexit
import os

from dagster import IOManagerDefinition
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from dagster_pipeline.definitions import build_graphiti_definitions
from dagster_pipeline.graphiti_resources import (
    LiveGraphitiEpisodeWriter,
    LiveGraphitiExtractor,
    SessionFactoryGraphitiChapterSource,
)
from dagster_pipeline.graphiti_sensors import SessionFactoryGraphitiChangeEventSource
from dagster_pipeline.graphiti_summary_resources import (
    LiveGraphitiChapterSummarizer,
    SessionFactoryGraphitiChapterSummaryStore,
)
from dagster_pipeline.io_managers import GraphitiDBIOManager


_DB_PATH = os.environ["NOVWR_NATIVE_LIVE_SQLITE_PATH"]
_ENGINE = create_engine(
    f"sqlite:///{_DB_PATH}",
    connect_args={"check_same_thread": False},
)
_SESSION_FACTORY = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=_ENGINE,
)
atexit.register(_ENGINE.dispose)


class LiveSQLiteChapterSource(SessionFactoryGraphitiChapterSource):
    db_path: str

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        self._session_factory = _SESSION_FACTORY


class LiveSQLiteChangeEventSource(SessionFactoryGraphitiChangeEventSource):
    db_path: str

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        self._session_factory = _SESSION_FACTORY


class LiveSQLiteSummaryStore(SessionFactoryGraphitiChapterSummaryStore):
    db_path: str

    def setup_for_execution(self, context) -> None:  # noqa: ARG002
        self._session_factory = _SESSION_FACTORY


def _build_definitions():
    return build_graphiti_definitions(
        graphiti_chapter_source=LiveSQLiteChapterSource(
            novel_id=0,
            db_path=_DB_PATH,
        ),
        graphiti_chapter_summarizer=LiveGraphitiChapterSummarizer(),
        graphiti_chapter_summary_store=LiveSQLiteSummaryStore(db_path=_DB_PATH),
        graphiti_extractor=LiveGraphitiExtractor(),
        graphiti_episode_writer=LiveGraphitiEpisodeWriter(),
        graphiti_change_event_source=LiveSQLiteChangeEventSource(db_path=_DB_PATH),
        io_manager=IOManagerDefinition.hardcoded_io_manager(
            GraphitiDBIOManager(session_factory=_SESSION_FACTORY)
        ),
    )


defs = _build_definitions()
