from __future__ import annotations

from pathlib import Path
import importlib.util
import sqlite3

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _load_migration_040():
    path = _repo_root() / "alembic" / "versions" / "040_add_pipeline_asset_checkpoints.py"
    spec = importlib.util.spec_from_file_location("migration_040", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _run_step(module, engine: sa.Engine, *, step: str) -> None:
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        ops = Operations(ctx)
        module.op = ops
        getattr(module, step)()


def _sqlite_table_names(db_path: Path) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    return {str(row[0]) for row in rows}


def _sqlite_index_names(db_path: Path) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
    return {str(row[0]) for row in rows}


def test_migration_040_creates_and_drops_checkpoint_tables(tmp_path: Path):
    db_path = tmp_path / "alembic_040.db"
    engine = sa.create_engine(f"sqlite:///{db_path}")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE novels (
                id INTEGER NOT NULL PRIMARY KEY,
                title TEXT NOT NULL
            )
            """
        )

    migration_040 = _load_migration_040()
    _run_step(migration_040, engine, step="upgrade")

    assert {
        "pipeline_asset_checkpoints",
        "pipeline_asset_outputs",
    }.issubset(_sqlite_table_names(db_path))
    assert {
        "ix_pipeline_asset_checkpoints_status",
        "ix_pipeline_asset_outputs_scope_created",
    }.issubset(_sqlite_index_names(db_path))

    _run_step(migration_040, engine, step="downgrade")

    assert "pipeline_asset_checkpoints" not in _sqlite_table_names(db_path)
    assert "pipeline_asset_outputs" not in _sqlite_table_names(db_path)
