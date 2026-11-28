"""成员对项目与系列的授权（Spec #43）。

``admin`` 与 ``editor_all`` 对所有项目都是 ``edit``，不需要逐条授权；授权表只对 ``member`` 生效。
项目没有数据库表，项目授权以项目名（即项目 ID）为目标；系列授权以系列 id 为目标，系列内现有与之后加入的项目都继承。
"""

from __future__ import annotations

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from lib.db.base import Base, TimestampMixin

#: 项目层级权限，由低到高。
PROJECT_PERMISSIONS = ("view", "edit")


class ProjectGrant(TimestampMixin, Base):
    """一位成员对一个项目的授权；同一成员同一项目只有一条。"""

    __tablename__ = "project_grants"
    __table_args__ = (Index("ix_project_grants_project_name", "project_name"),)

    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    project_name: Mapped[str] = mapped_column(String(200), primary_key=True)
    permission: Mapped[str] = mapped_column(String(8), nullable=False)


class SeriesGrant(TimestampMixin, Base):
    """一位成员对一个系列的授权；系列删除时一并删除。"""

    __tablename__ = "series_grants"
    __table_args__ = (Index("ix_series_grants_series_id", "series_id"),)

    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("series.id", ondelete="CASCADE"), primary_key=True)
    permission: Mapped[str] = mapped_column(String(8), nullable=False)
