"""Add summary field to chapters.

Graphiti ingest stores the latest Dify-style chapter recap directly on the
chapter row. Writer-context history reads chapters.summary instead of Neo4j
Episodic content.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "041"
down_revision: Union[str, None] = "040"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_TABLE = "chapters"
_COLUMN = "summary"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if _TABLE not in tables:
        return

    cols = {col["name"] for col in inspector.get_columns(_TABLE)}
    if _COLUMN in cols:
        return

    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.add_column(sa.Column(_COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if _TABLE not in tables:
        return

    cols = {col["name"] for col in inspector.get_columns(_TABLE)}
    if _COLUMN not in cols:
        return

    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.drop_column(_COLUMN)
