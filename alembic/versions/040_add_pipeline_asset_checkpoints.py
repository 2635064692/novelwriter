"""Add pipeline asset checkpoint/output tables.

Per-Dagster-asset checkpoint rows let the Graphiti ingest workflow resume from
the failed asset instead of recomputing the whole chapter chain. Outputs are
stored separately so IO managers can load upstream values across runs.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "040"
down_revision: Union[str, None] = "039"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "pipeline_asset_outputs" not in tables:
        op.create_table(
            "pipeline_asset_outputs",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("novel_id", sa.Integer(), sa.ForeignKey("novels.id"), nullable=False),
            sa.Column("asset_kind", sa.String(50), nullable=False),
            sa.Column("chapter_number", sa.Integer(), nullable=False),
            sa.Column("dagster_asset_key", sa.String(128), nullable=False),
            sa.Column("input_fingerprint", sa.String(64), nullable=False),
            sa.Column("payload_json", sa.JSON(), nullable=True),
            sa.Column("payload_blob", sa.LargeBinary(), nullable=True),
            sa.Column("serializer", sa.String(32), nullable=False, server_default="json:v1"),
            sa.Column(
                "schema_version",
                sa.String(32),
                nullable=False,
                server_default="graphiti-json-v1",
            ),
            sa.Column("payload_hash", sa.String(64), nullable=False),
            sa.Column("dagster_run_id", sa.String(64), nullable=True),
            sa.Column("output_metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
            sa.UniqueConstraint(
                "novel_id",
                "asset_kind",
                "chapter_number",
                "dagster_asset_key",
                "input_fingerprint",
                name="uq_pipeline_asset_outputs_scope_fingerprint",
            ),
        )
        op.create_index(
            "ix_pipeline_asset_outputs_scope_created",
            "pipeline_asset_outputs",
            ["novel_id", "asset_kind", "chapter_number", "dagster_asset_key", "created_at"],
        )
        op.create_index(
            "ix_pipeline_asset_outputs_dagster_run_id",
            "pipeline_asset_outputs",
            ["dagster_run_id"],
        )

    tables = set(sa.inspect(bind).get_table_names())
    if "pipeline_asset_checkpoints" not in tables:
        op.create_table(
            "pipeline_asset_checkpoints",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("novel_id", sa.Integer(), sa.ForeignKey("novels.id"), nullable=False),
            sa.Column("asset_kind", sa.String(50), nullable=False),
            sa.Column("chapter_number", sa.Integer(), nullable=False),
            sa.Column("dagster_asset_key", sa.String(128), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="missing"),
            sa.Column("input_fingerprint", sa.String(64), nullable=False),
            sa.Column("upstream_fingerprints", sa.JSON(), nullable=True),
            sa.Column("output_id", sa.Integer(), nullable=True),
            sa.Column("dagster_run_id", sa.String(64), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("details", sa.JSON(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now()),
            sa.UniqueConstraint(
                "novel_id",
                "asset_kind",
                "chapter_number",
                "dagster_asset_key",
                name="uq_pipeline_asset_checkpoints_scope",
            ),
        )
        op.create_index(
            "ix_pipeline_asset_checkpoints_status",
            "pipeline_asset_checkpoints",
            ["asset_kind", "status", "updated_at"],
        )
        op.create_index(
            "ix_pipeline_asset_checkpoints_dagster_run_id",
            "pipeline_asset_checkpoints",
            ["dagster_run_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "pipeline_asset_checkpoints" in tables:
        op.drop_index(
            "ix_pipeline_asset_checkpoints_dagster_run_id",
            table_name="pipeline_asset_checkpoints",
        )
        op.drop_index(
            "ix_pipeline_asset_checkpoints_status",
            table_name="pipeline_asset_checkpoints",
        )
        op.drop_table("pipeline_asset_checkpoints")

    tables = set(sa.inspect(bind).get_table_names())
    if "pipeline_asset_outputs" in tables:
        op.drop_index(
            "ix_pipeline_asset_outputs_dagster_run_id",
            table_name="pipeline_asset_outputs",
        )
        op.drop_index(
            "ix_pipeline_asset_outputs_scope_created",
            table_name="pipeline_asset_outputs",
        )
        op.drop_table("pipeline_asset_outputs")
