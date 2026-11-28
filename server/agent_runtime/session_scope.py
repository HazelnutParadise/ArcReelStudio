"""Agent 会话的作用域：项目会话绑定一个项目，工作台会话不绑定任何项目。

会话元数据的 ``project_name`` 为空串即工作台会话（项目名不可能为空，两者不会混淆）。工作台会话的工作目录是
当前用户自己的工作台目录（``<数据根>/users/<user_id>/workspace``），不在任何项目目录之下；它只拿到不作用于
既有项目的工具，读写不到项目内容。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from lib.db.repositories.usage_repo import workspace_usage_key
from lib.infra.data_root_layout import DataRootLayout

#: 工作台会话在会话元数据里的 ``project_name``
WORKSPACE_SCOPE = ""

SessionKind = Literal["project", "workspace"]


def is_workspace_scope(project_name: str) -> bool:
    """``project_name`` 是否表示工作台会话。"""
    return project_name == WORKSPACE_SCOPE


def session_kind(project_name: str) -> SessionKind:
    return "workspace" if is_workspace_scope(project_name) else "project"


def usage_project_name(project_name: str, owner_account_id: str | None) -> str:
    """会话用量记账用的项目名：工作台会话记在所属账号的工作台用量键下（``:workspace:<账号 id>``）。

    用量表里的空项目名已归端点试跑；带冒号的键不可能是项目名。键里带账号，逐条记录的读取据此只给所属账号看
    （prompt 与会话 id 属于这段私人对话），前端把这类键显示为「工作台 Agent」。
    """
    return workspace_usage_key(owner_account_id) if is_workspace_scope(project_name) else project_name


def ensure_workspace_dir(layout: DataRootLayout, user_id: str) -> Path:
    """当前用户的工作台目录，不存在时建出来（CLI 需要一个存在的 cwd）。``user_id`` 非法时抛 ``ValueError``。"""
    path = layout.user_workspace_dir(user_id)
    if not path.is_dir():
        path.mkdir(parents=True, exist_ok=True)
    return path


__all__ = [
    "WORKSPACE_SCOPE",
    "SessionKind",
    "ensure_workspace_dir",
    "is_workspace_scope",
    "session_kind",
    "usage_project_name",
]
