"""workspace session owner

Revision ID: 0003wsowner
Revises: 0002memberperms
Create Date: 2026-11-28 21:00:00.000000

工作台会话（``project_name`` 为空串，见 docs/adr/0137）属于建立它的账号：新增 ``owner_account_id``，只有这个账号
能列出、读取、发言、回答其中的提问。项目会话不用这一列（为 NULL），可见范围仍按项目权限。

既有的工作台会话（功能尚未发布，生产环境没有）升级后 ``owner_account_id`` 为 NULL：不属于任何账号，谁都看不到，
等同失效；不猜测归属，免得把一段对话交给错误的人。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003wsowner"
down_revision: str | Sequence[str] | None = "0002memberperms"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_sessions", schema=None) as batch_op:
        batch_op.add_column(sa.Column("owner_account_id", sa.String(), nullable=True))
        batch_op.create_index("idx_agent_sessions_owner", ["owner_account_id", "updated_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("agent_sessions", schema=None) as batch_op:
        batch_op.drop_index("idx_agent_sessions_owner")
        batch_op.drop_column("owner_account_id")
