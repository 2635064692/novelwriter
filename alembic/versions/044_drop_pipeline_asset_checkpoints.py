"""Drop the retired Graphiti pipeline asset checkpoint table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "044"
down_revision: Union[str, None] = "043"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "pipeline_asset_checkpoints" in sa.inspect(bind).get_table_names():
        op.drop_table("pipeline_asset_checkpoints")


def downgrade() -> None:
    bind = op.get_bind()
    if "pipeline_asset_checkpoints" in sa.inspect(bind).get_table_names():
        return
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
