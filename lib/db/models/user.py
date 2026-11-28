"""User model for multi-user infrastructure."""

import sqlalchemy as sa
from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from lib.db.base import Base, TimestampMixin

#: 工作区角色（Spec #43）：``admin`` 拥有全部权限，包括成员管理与全局设定；``editor_all`` 可编辑所有项目，
#: 不能管理成员与管理员专属的全局设定；``member`` 只能使用被授权的项目。
USER_ROLES = ("admin", "editor_all", "member")
#: 不需要逐个授权、对所有项目都有编辑权限的角色。
FULL_PROJECT_ACCESS_ROLES = frozenset({"admin", "editor_all"})


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    username: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False, server_default="member")
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=sa.true())
    # 为空表示该账号还不能登录（默认管理员在启动初始化前即如此）
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    # 改密码、停用或改角色时加一，令牌里的版本不一致即失效
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
