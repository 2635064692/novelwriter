# SPDX-FileCopyrightText: 2026 Isaac.X.Ω.Yuan
# SPDX-License-Identifier: AGPL-3.0-only

"""Dagster resources for the PoC pipeline.

Resources externalize data access so asset bodies stay pure. The PoC ships
an in-memory chapter source (self-contained, no DB) plus a SQLAlchemy
session factory source that mirrors the live ``DerivedAssetJob`` adapter
contract for future wiring against the real database. An in-memory
``ConfigurableIOManager`` demonstrates how Dagster separates computation
from persistence (design-doc §3.2 IOManager concept).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from dagster import ConfigurableIOManager, ConfigurableResource
from sqlalchemy.orm import Session, sessionmaker


@dataclass(slots=True, frozen=True)
class ChapterInput:
    chapter_id: int
    text: str


class ChapterSource(ConfigurableResource):
    """Base chapter source used as the asset resource-dependency type.

    Annotating the asset parameter with this base lets Dagster distinguish a
    resource dependency from an upstream-asset dependency, while allowing the
    concrete source (in-memory vs. DB-backed) to be swapped at the
    ``Definitions`` / ``materialize`` boundary.
    """

    def load(self) -> list[ChapterInput]:
        raise NotImplementedError


class InMemoryChapterSource(ChapterSource):
    """Self-contained chapter source for PoC runs and unit tests.

    Keeps the pipeline runnable without a database while still exercising
    the resource-injection seam.
    """

    chapters: list[str]

    def load(self) -> list[ChapterInput]:
        return [
            ChapterInput(chapter_id=index, text=text)
            for index, text in enumerate(self.chapters)
            if (text or "").strip()
        ]


class SessionFactoryChapterSource(ChapterSource):
    """Chapter source backed by a SQLAlchemy ``session_factory``.

    Mirrors the ``session_factory: Callable[[], Session]`` contract used by
    ``app.core.derived_assets.jobs.DerivedAssetJobAdapter`` so this PoC can be
    pointed at the live database once the selection review moves past PoC.
    """

    session_factory: Any
    novel_id: int

    def load(self) -> list[ChapterInput]:
        from app.models import Chapter  # imported lazily to keep PoC decoupled

        db = self.session_factory()
        try:
            rows = (
                db.query(Chapter.id, Chapter.content)
                .filter(Chapter.novel_id == self.novel_id)
                .order_by(Chapter.chapter_number.asc())
                .all()
            )
            return [
                ChapterInput(chapter_id=chapter_id, text=content or "")
                for chapter_id, content in rows
                if (content or "").strip()
            ]
        finally:
            db.close()


class InMemoryIOManager(ConfigurableIOManager):
    """IOManager that retains materialized outputs in a class-level dict.

    Stand-in for a real IOManager (filesystem/S3/DB): demonstrates the
    compute/persistence split without external infra. Because Dagster may
    re-instantiate pythonic resources from serialized config between setup
    and execution, outputs are written to a class-level ``store`` so they
    survive re-instantiation. Tests read ``InMemoryIOManager.store`` after
    ``materialize`` (clearing it first to isolate runs).
    """

    store: dict[str, Any] = {}

    def handle_output(self, context, obj) -> None:
        type(self).store[context.asset_key.to_user_string()] = obj

    def load_input(self, context) -> Any:
        upstream = context.upstream_output
        return type(self).store[upstream.asset_key.to_user_string()]


def make_session_factory(engine) -> Callable[[], Session]:
    """Build a ``session_factory`` from a SQLAlchemy engine.

    Lets tests construct a ``SessionFactoryChapterSource`` against an
    in-memory SQLite engine reusing the app's ``Base`` metadata.
    """
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


__all__ = [
    "ChapterInput",
    "ChapterSource",
    "InMemoryChapterSource",
    "SessionFactoryChapterSource",
    "InMemoryIOManager",
    "make_session_factory",
]
