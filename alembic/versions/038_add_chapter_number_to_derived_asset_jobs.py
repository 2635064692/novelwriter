"""Add chapter_number to derived_asset_jobs for per-chapter graphiti jobs.

window_index keeps chapter_number=NULL (one job per novel); graphiti carries a
concrete chapter number so each chapter gets its own job row. NULL is excluded
from UNIQUE on SQLite/MySQL/Postgres, so NULL rows coexist with per-chapter rows.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "038"
down_revision: Union[str, None] = "037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_OLD_UNIQUE = "uq_derived_asset_jobs_novel_asset_kind"
_NEW_UNIQUE = "uq_derived_asset_jobs_novel_asset_kind_chapter"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "derived_asset_jobs" not in tables:
        return

    existing_uniques = {
        (uc["name"], tuple(uc["column_names"]))
        for uc in inspector.get_unique_constraints("derived_asset_jobs")
    }
    cols = {col["name"] for col in inspector.get_columns("derived_asset_jobs")}

    has_old_unique = _OLD_UNIQUE in {name for name, _cols in existing_uniques}
    missing_chapter = "chapter_number" not in cols
    missing_new_unique = _NEW_UNIQUE not in {name for name, _cols in existing_uniques}

    if not (has_old_unique or missing_chapter or missing_new_unique):
        return

    with op.batch_alter_table("derived_asset_jobs") as batch_op:
        if has_old_unique:
            batch_op.drop_constraint(_OLD_UNIQUE, type_="unique")
        if missing_chapter:
            batch_op.add_column(sa.Column("chapter_number", sa.Integer(), nullable=True))
        if missing_new_unique:
            batch_op.create_unique_constraint(
                _NEW_UNIQUE, ["novel_id", "asset_kind", "chapter_number"]
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "derived_asset_jobs" not in tables:
        return

    existing_uniques = {
        (uc["name"], tuple(uc["column_names"]))
        for uc in inspector.get_unique_constraints("derived_asset_jobs")
    }
    cols = {col["name"] for col in inspector.get_columns("derived_asset_jobs")}

    has_new_unique = _NEW_UNIQUE in {name for name, _cols in existing_uniques}
    has_chapter = "chapter_number" in cols
    missing_old_unique = _OLD_UNIQUE not in {name for name, _cols in existing_uniques}

    if not (has_new_unique or has_chapter or missing_old_unique):
        return

    with op.batch_alter_table("derived_asset_jobs") as batch_op:
        if has_new_unique:
            batch_op.drop_constraint(_NEW_UNIQUE, type_="unique")
        if has_chapter:
            batch_op.drop_column("chapter_number")
        if missing_old_unique:
            batch_op.create_unique_constraint(
                _OLD_UNIQUE, ["novel_id", "asset_kind"]
            )
