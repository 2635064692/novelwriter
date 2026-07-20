"""Add chapter graph_ready/status/error and novel graph_revision.

Graphiti ingestion tracks per-chapter readiness (graph_ready) and a per-novel
graph_revision counter (independent from window_index_revision) for the
DerivedAssetJob graphiti asset_kind.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "037"
down_revision: Union[str, None] = "036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_GRAPH_READY_INDEX = "ix_chapters_novel_graph_ready"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "chapters" in tables:
        chapter_cols = {col["name"] for col in inspector.get_columns("chapters")}
        with op.batch_alter_table("chapters") as batch_op:
            if "graph_ready" not in chapter_cols:
                batch_op.add_column(
                    sa.Column(
                        "graph_ready",
                        sa.Boolean(),
                        nullable=False,
                        server_default=sa.false(),
                    )
                )
            if "graph_status" not in chapter_cols:
                batch_op.add_column(
                    sa.Column(
                        "graph_status",
                        sa.String(length=20),
                        nullable=False,
                        server_default="missing",
                    )
                )
            if "graph_error" not in chapter_cols:
                batch_op.add_column(
                    sa.Column("graph_error", sa.Text(), nullable=True)
                )

        existing_indexes = {idx["name"] for idx in inspector.get_indexes("chapters")}
        if _GRAPH_READY_INDEX not in existing_indexes:
            op.create_index(_GRAPH_READY_INDEX, "chapters", ["novel_id", "graph_ready"])

    if "novels" in tables:
        novel_cols = {col["name"] for col in inspector.get_columns("novels")}
        if "graph_revision" not in novel_cols:
            with op.batch_alter_table("novels") as batch_op:
                batch_op.add_column(
                    sa.Column(
                        "graph_revision",
                        sa.Integer(),
                        nullable=False,
                        server_default="0",
                    )
                )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "novels" in tables:
        novel_cols = {col["name"] for col in inspector.get_columns("novels")}
        if "graph_revision" in novel_cols:
            with op.batch_alter_table("novels") as batch_op:
                batch_op.drop_column("graph_revision")

    if "chapters" in tables:
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("chapters")}
        if _GRAPH_READY_INDEX in existing_indexes:
            op.drop_index(_GRAPH_READY_INDEX, table_name="chapters")

        chapter_cols = {col["name"] for col in inspector.get_columns("chapters")}
        with op.batch_alter_table("chapters") as batch_op:
            if "graph_error" in chapter_cols:
                batch_op.drop_column("graph_error")
            if "graph_status" in chapter_cols:
                batch_op.drop_column("graph_status")
            if "graph_ready" in chapter_cols:
                batch_op.drop_column("graph_ready")
