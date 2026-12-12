"""Widen the collection rule history window to 30 years.

中央经济工作会议的可核对通稿最早只到 2005 年（中国人大网历史存档），而旧的
``history_years`` 上限是 20 年：按滚动窗口计算，2026 年只能回溯到 2006-12，
2005 年的种子必然落在窗口之外。这里把 CHECK 约束放宽到 30 年，使历史存档类
规则可以覆盖 2005 年及以后的全部会议；默认值仍然是 5 年，管理员不修改时不会
改变现有行为。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONSTRAINT = "ck_collection_rules_history_years"


def upgrade() -> None:
    # 上一次迁移若在重建表的中途失败，会留下这张临时表；先清掉，否则重建时报
    # 「table _alembic_tmp_collection_rules already exists」。
    op.execute("DROP TABLE IF EXISTS _alembic_tmp_collection_rules")
    with op.batch_alter_table("collection_rules", schema=None) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, "history_years BETWEEN 1 AND 30")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS _alembic_tmp_collection_rules")
    with op.batch_alter_table("collection_rules", schema=None) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, "history_years BETWEEN 1 AND 20")
