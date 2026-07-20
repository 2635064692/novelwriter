"""Add Graphiti durable outbox and version-addressed asset outputs."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "043"
down_revision: Union[str, None] = "042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "graphiti_change_events" not in tables:
        op.create_table(
            "graphiti_change_events",
            sa.Column("event_id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("novel_id", sa.Integer(), sa.ForeignKey("novels.id"), nullable=False),
            sa.Column("chapter_number", sa.Integer(), nullable=True),
            sa.Column("operation", sa.String(20), nullable=False),
            sa.Column("source_trigger_version", sa.String(64), nullable=False),
            sa.Column(
                "retry_generation",
                sa.Integer(),
                nullable=False,
                server_default="0",
            ),
            sa.Column("event_metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.CheckConstraint(
                "operation IN ('create', 'update', 'delete', 'retry', 'invalidate')",
                name="ck_graphiti_change_events_operation",
            ),
        )
        op.create_index(
            "ix_graphiti_change_events_scope_event",
            "graphiti_change_events",
            ["novel_id", "chapter_number", "event_id"],
        )
        op.create_index(
            "ix_graphiti_change_events_created",
            "graphiti_change_events",
            ["created_at", "event_id"],
        )

    if "pipeline_asset_outputs" not in tables:
        return

    columns = {column["name"] for column in sa.inspect(bind).get_columns("pipeline_asset_outputs")}
    with op.batch_alter_table("pipeline_asset_outputs") as batch_op:
        if "partition_key" not in columns:
            batch_op.add_column(sa.Column("partition_key", sa.String(255), nullable=True))
        if "data_version" not in columns:
            batch_op.add_column(sa.Column("data_version", sa.String(64), nullable=True))

    # Preserve every legacy output under the canonical chapter partition. The
    # legacy fingerprint is the best available version identity for old rows.
    op.execute(
        sa.text(
            """
            UPDATE pipeline_asset_outputs
            SET partition_key = 'v1:' || novel_id || ':' || chapter_number,
                data_version = input_fingerprint
            WHERE partition_key IS NULL OR data_version IS NULL
            """
        )
        if bind.dialect.name == "sqlite"
        else sa.text(
            """
            UPDATE pipeline_asset_outputs
            SET partition_key = CONCAT('v1:', novel_id, ':', chapter_number),
                data_version = input_fingerprint
            WHERE partition_key IS NULL OR data_version IS NULL
            """
        )
    )

    unique_names = {
        constraint["name"]
        for constraint in sa.inspect(bind).get_unique_constraints("pipeline_asset_outputs")
    }
    if "uq_pipeline_asset_outputs_partition_version" not in unique_names:
        with op.batch_alter_table("pipeline_asset_outputs") as batch_op:
            batch_op.create_unique_constraint(
                "uq_pipeline_asset_outputs_partition_version",
                ["asset_kind", "dagster_asset_key", "partition_key", "data_version"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "pipeline_asset_outputs" in tables:
        columns = {
            column["name"]
            for column in sa.inspect(bind).get_columns("pipeline_asset_outputs")
        }
        unique_names = {
            constraint["name"]
            for constraint in sa.inspect(bind).get_unique_constraints(
                "pipeline_asset_outputs"
            )
        }
        with op.batch_alter_table("pipeline_asset_outputs") as batch_op:
            if "uq_pipeline_asset_outputs_partition_version" in unique_names:
                batch_op.drop_constraint(
                    "uq_pipeline_asset_outputs_partition_version",
                    type_="unique",
                )
            if "data_version" in columns:
                batch_op.drop_column("data_version")
            if "partition_key" in columns:
                batch_op.drop_column("partition_key")

    if "graphiti_change_events" in tables:
        op.drop_index(
            "ix_graphiti_change_events_created",
            table_name="graphiti_change_events",
        )
        op.drop_index(
            "ix_graphiti_change_events_scope_event",
            table_name="graphiti_change_events",
        )
        op.drop_table("graphiti_change_events")
