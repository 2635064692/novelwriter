from __future__ import annotations

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "043_add_graphiti_change_events_and_output_versions.py"
    )
    spec = importlib.util.spec_from_file_location("migration_043", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(module, engine: sa.Engine, step: str) -> None:
    with engine.begin() as connection:
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, step)()


def test_migration_adds_outbox_and_backfills_output_address(tmp_path: Path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE novels (id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE pipeline_asset_outputs (
                id INTEGER PRIMARY KEY,
                novel_id INTEGER NOT NULL,
                asset_kind VARCHAR(50) NOT NULL,
                chapter_number INTEGER NOT NULL,
                dagster_asset_key VARCHAR(128) NOT NULL,
                input_fingerprint VARCHAR(64) NOT NULL,
                payload_hash VARCHAR(64) NOT NULL,
                FOREIGN KEY(novel_id) REFERENCES novels(id),
                CONSTRAINT uq_pipeline_asset_outputs_scope_fingerprint UNIQUE (
                    novel_id, asset_kind, chapter_number,
                    dagster_asset_key, input_fingerprint
                )
            )
            """
        )
        connection.exec_driver_sql("INSERT INTO novels (id, title) VALUES (7, 'N')")
        connection.exec_driver_sql(
            """
            INSERT INTO pipeline_asset_outputs (
                id, novel_id, asset_kind, chapter_number,
                dagster_asset_key, input_fingerprint, payload_hash
            ) VALUES (1, 7, 'graphiti', 3, 'source', 'abc', 'payload')
            """
        )

    migration = _load_migration()
    _run(migration, engine, "upgrade")

    inspector = sa.inspect(engine)
    assert "graphiti_change_events" in inspector.get_table_names()
    assert {"partition_key", "data_version"}.issubset(
        {column["name"] for column in inspector.get_columns("pipeline_asset_outputs")}
    )
    with engine.connect() as connection:
        row = connection.execute(
            sa.text(
                "SELECT partition_key, data_version FROM pipeline_asset_outputs WHERE id=1"
            )
        ).one()
    assert row == ("v1:7:3", "abc")
    assert "uq_pipeline_asset_outputs_partition_version" in {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("pipeline_asset_outputs")
    }

    _run(migration, engine, "downgrade")
    inspector = sa.inspect(engine)
    assert "graphiti_change_events" not in inspector.get_table_names()
    assert "partition_key" not in {
        column["name"] for column in inspector.get_columns("pipeline_asset_outputs")
    }
