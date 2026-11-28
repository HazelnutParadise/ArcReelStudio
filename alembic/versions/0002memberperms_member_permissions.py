"""member permissions

Revision ID: 0002memberperms
Revises: 0001baseline
Create Date: 2026-11-28 12:00:00.000000

Spec #43：工作区角色改为 ``admin`` / ``editor_all`` / ``member``，新增项目授权表与系列授权表。
既有 ``user`` 全部转为 ``editor_all``，升级后每个人可用范围与升级前相同；``admin`` 不变。
降级时 ``editor_all`` 与 ``member`` 都回到 ``user``（旧版只有这一种非管理员角色），授权表随之删除。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002memberperms"
down_revision: str | Sequence[str] | None = "0001baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "project_grants",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("project_name", sa.String(length=200), nullable=False),
        sa.Column("permission", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "project_name"),
    )
    with op.batch_alter_table("project_grants", schema=None) as batch_op:
        batch_op.create_index("ix_project_grants_project_name", ["project_name"], unique=False)

    op.create_table(
        "series_grants",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("permission", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["series.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "series_id"),
    )
    with op.batch_alter_table("series_grants", schema=None) as batch_op:
        batch_op.create_index("ix_series_grants_series_id", ["series_id"], unique=False)

    op.execute(sa.text("UPDATE users SET role = 'editor_all' WHERE role = 'user'"))
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("role", existing_type=sa.String(), server_default="member", existing_nullable=False)


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("role", existing_type=sa.String(), server_default="user", existing_nullable=False)
    op.execute(sa.text("UPDATE users SET role = 'user' WHERE role IN ('editor_all', 'member')"))

    with op.batch_alter_table("series_grants", schema=None) as batch_op:
        batch_op.drop_index("ix_series_grants_series_id")
    op.drop_table("series_grants")
    with op.batch_alter_table("project_grants", schema=None) as batch_op:
        batch_op.drop_index("ix_project_grants_project_name")
    op.drop_table("project_grants")
