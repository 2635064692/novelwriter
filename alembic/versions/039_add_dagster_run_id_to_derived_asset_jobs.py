"""Add dagster_run_id to derived_asset_jobs for run-backlink tracking.

dagster_run_id stores the Dagster run identifier so the viewer API can
cross-reference runs with business-level job rows. NULL means the run_id
was never recorded (e.g., jobs completed before this migration).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "039"
down_revision: Union[str, None] = "038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "derived_asset_jobs" not in tables:
        return

    cols = {col["name"] for col in inspector.get_columns("derived_asset_jobs")}
    if "dagster_run_id" not in cols:
        with op.batch_alter_table("derived_asset_jobs") as batch_op:
            batch_op.add_column(
                sa.Column("dagster_run_id", sa.String(64), nullable=True)
            )

    existing_indexes = {
        idx["name"] for idx in inspector.get_indexes("derived_asset_jobs")
    }
    if "ix_derived_asset_jobs_dagster_run_id" not in existing_indexes:
        op.create_index(
            "ix_derived_asset_jobs_dagster_run_id",
            "derived_asset_jobs",
            ["dagster_run_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "derived_asset_jobs" not in tables:
        return

    existing_indexes = {
        idx["name"] for idx in inspector.get_indexes("derived_asset_jobs")
    }
    if "ix_derived_asset_jobs_dagster_run_id" in existing_indexes:
        op.drop_index(
            "ix_derived_asset_jobs_dagster_run_id",
            table_name="derived_asset_jobs",
        )

    cols = {col["name"] for col in inspector.get_columns("derived_asset_jobs")}
    if "dagster_run_id" in cols:
        with op.batch_alter_table("derived_asset_jobs") as batch_op:
            batch_op.drop_column("dagster_run_id")
