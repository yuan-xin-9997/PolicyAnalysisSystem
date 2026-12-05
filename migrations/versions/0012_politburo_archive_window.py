"""Widen the packaged Politburo meeting rule to the full archived inventory.

The bootstrap loader only creates missing rules and never rewrites an
existing row, so an installed database would keep the original five-year
window and the narrow headline keyword. The packaged seed manifest now
contains every meeting from the 十八届 Politburo (2012-11-16) onward, and the
official headlines use several variants, so the default rule is upgraded in
place. Only untouched defaults are migrated: an administrator who already
customized the history window or the keyword list keeps those values.
"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_POLITBURO_CATEGORY = "politburo_meeting"
_OLD_KEYWORDS = '["中共中央政治局召开会议"]'
_NEW_KEYWORDS = '["中央政治局召开会议","中央政治局会议","中央政治局召开专门会议","主持政治局会议"]'


def upgrade() -> None:
    op.get_bind().execute(
        text(
            "UPDATE collection_rules SET history_years = 20 "
            "WHERE history_years = 5 AND category_id IN "
            "(SELECT id FROM policy_categories WHERE code = :category)"
        ).bindparams(category=_POLITBURO_CATEGORY)
    )
    op.get_bind().execute(
        text(
            "UPDATE collection_rules SET include_keywords_json = :keywords "
            "WHERE include_keywords_json = :old_keywords AND category_id IN "
            "(SELECT id FROM policy_categories WHERE code = :category)"
        ).bindparams(
            keywords=_NEW_KEYWORDS,
            old_keywords=_OLD_KEYWORDS,
            category=_POLITBURO_CATEGORY,
        )
    )


def downgrade() -> None:
    op.get_bind().execute(
        text(
            "UPDATE collection_rules SET include_keywords_json = :old_keywords "
            "WHERE include_keywords_json = :keywords AND category_id IN "
            "(SELECT id FROM policy_categories WHERE code = :category)"
        ).bindparams(
            old_keywords=_OLD_KEYWORDS,
            keywords=_NEW_KEYWORDS,
            category=_POLITBURO_CATEGORY,
        )
    )
    op.get_bind().execute(
        text(
            "UPDATE collection_rules SET history_years = 5 "
            "WHERE history_years = 20 AND category_id IN "
            "(SELECT id FROM policy_categories WHERE code = :category)"
        ).bindparams(category=_POLITBURO_CATEGORY)
    )
