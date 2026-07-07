from __future__ import annotations

import pytest

from dagster_pipeline.resources import InMemoryChapterSource, InMemoryIOManager


@pytest.fixture
def in_memory_io_manager():
    """Fresh class-level store per test; IOManager writes survive resource
    re-instantiation only on the class attribute, so reset it around each test."""
    InMemoryIOManager.store = {}
    yield InMemoryIOManager
    InMemoryIOManager.store = {}


@pytest.fixture
def default_resources(in_memory_io_manager):
    """Minimal resource bindings for in-process materialize."""
    from dagster_pipeline.resources import InMemoryChapterSource

    return {
        "chapter_source": InMemoryChapterSource(chapters=[]),
        "io_manager": in_memory_io_manager(store={}),
    }


def chapters_resource(texts: list[str]) -> dict:
    """Convenience chapter-source binding for inline test data."""
    return {"chapter_source": InMemoryChapterSource(chapters=texts)}
