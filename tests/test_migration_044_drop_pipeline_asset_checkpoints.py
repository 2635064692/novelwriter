from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def _load_migration():
    path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "044_drop_pipeline_asset_checkpoints.py"
    )
    spec = importlib.util.spec_from_file_location("migration_044", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(module, engine: sa.Engine, step: str) -> None:
    with engine.begin() as connection:
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, step)()


def test_upgrade_drops_checkpoint_table_and_preserves_durable_outputs(tmp_path: Path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE novels (id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE pipeline_asset_checkpoints (id INTEGER PRIMARY KEY)"
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE pipeline_asset_outputs (
                id INTEGER PRIMARY KEY,
                payload_hash VARCHAR(64) NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            "INSERT INTO pipeline_asset_outputs (id, payload_hash) VALUES (1, 'kept')"
        )
        connection.exec_driver_sql(
            "INSERT INTO pipeline_asset_checkpoints (id) VALUES (9)"
        )

    backup_path = tmp_path / "migration.pre-044.backup.db"
    shutil.copy2(tmp_path / "migration.db", backup_path)

    migration = _load_migration()
    _run(migration, engine, "upgrade")

    inspector = sa.inspect(engine)
    assert "pipeline_asset_checkpoints" not in inspector.get_table_names()
    assert "pipeline_asset_outputs" in inspector.get_table_names()
    with engine.connect() as connection:
        assert connection.exec_driver_sql(
            "SELECT payload_hash FROM pipeline_asset_outputs WHERE id=1"
        ).scalar_one() == "kept"

    restored = sa.create_engine(f"sqlite:///{backup_path}")
    assert "pipeline_asset_checkpoints" in sa.inspect(restored).get_table_names()
    with restored.connect() as connection:
        assert connection.exec_driver_sql(
            "SELECT id FROM pipeline_asset_checkpoints"
        ).scalar_one() == 9
        assert connection.exec_driver_sql(
            "SELECT payload_hash FROM pipeline_asset_outputs"
        ).scalar_one() == "kept"


def test_downgrade_recreates_schema_without_claiming_data_restore(tmp_path: Path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'downgrade.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE novels (id INTEGER PRIMARY KEY, title TEXT NOT NULL)"
        )

    migration = _load_migration()
    _run(migration, engine, "downgrade")

    inspector = sa.inspect(engine)
    assert "pipeline_asset_checkpoints" in inspector.get_table_names()
    assert {"novel_id", "dagster_asset_key", "input_fingerprint"}.issubset(
        {column["name"] for column in inspector.get_columns("pipeline_asset_checkpoints")}
    )
