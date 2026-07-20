"""Refresh built-in system/continuation prompts for narrative_summary.

Adds the {narrative_summary} CONTINUATION placeholder and SYSTEM guidance for
long-range historical overview injection. Only rows that still lack the new
placeholder/tag are updated so operator customizations that already satisfy the
contract remain untouched.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "042"
down_revision: Union[str, None] = "041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "prompt_templates" not in set(inspector.get_table_names()):
        return

    from app.core.text.catalog import PromptKey
    from app.core.text.zh import _TEMPLATES

    for key in (PromptKey.SYSTEM, PromptKey.CONTINUATION):
        tmpl = _TEMPLATES.get(key)
        if not tmpl:
            continue
        # Refresh built-in rows that lag the catalog placeholder/tag contract.
        if key is PromptKey.CONTINUATION:
            where_clause = (
                "key = :key AND built_in = true "
                "AND (template IS NULL OR template NOT LIKE :marker)"
            )
            params = {"key": key.value, "marker": "%{narrative_summary}%", "template": tmpl}
        else:
            where_clause = (
                "key = :key AND built_in = true "
                "AND (template IS NULL OR template NOT LIKE :marker)"
            )
            params = {"key": key.value, "marker": "%<narrative_summary>%", "template": tmpl}

        bind.execute(
            sa.text(
                f"UPDATE prompt_templates SET template = :template, version = version + 1 "
                f"WHERE {where_clause}"
            ),
            params,
        )


def downgrade() -> None:
    # Prompt wording is not rolled back; operator history lives in prompt_versions.
    return
