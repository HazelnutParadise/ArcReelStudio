"""Agent 会话的作用域：项目会话绑定一个项目，工作台会话不绑定任何项目。

会话元数据的 ``project_name`` 为空串即工作台会话（项目名不可能为空，两者不会混淆）。工作台会话的工作目录是
当前用户自己的工作台目录（``<数据根>/users/<user_id>/workspace``），不在任何项目目录之下；它只拿到不作用于
既有项目的工具，读写不到项目内容。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from lib.infra.data_root_layout import DataRootLayout

#: 工作台会话在会话元数据里的 ``project_name``
WORKSPACE_SCOPE = ""
#: 工作台会话的用量记在这个键名下。用量表里的空项目名已归端点试跑；带冒号的键不可能是项目名，
#: 与「不是项目的消费者」的既有写法一致。前端用量页把它显示为「工作台 Agent」。
WORKSPACE_USAGE_PROJECT = ":workspace"

SessionKind = Literal["project", "workspace"]


def is_workspace_scope(project_name: str) -> bool:
    """``project_name`` 是否表示工作台会话。"""
    return project_name == WORKSPACE_SCOPE


def session_kind(project_name: str) -> SessionKind:
    return "workspace" if is_workspace_scope(project_name) else "project"


def usage_project_name(project_name: str) -> str:
    """会话用量记账用的项目名：工作台会话记在 :data:`WORKSPACE_USAGE_PROJECT` 下。"""
    return WORKSPACE_USAGE_PROJECT if is_workspace_scope(project_name) else project_name


def ensure_workspace_dir(layout: DataRootLayout, user_id: str) -> Path:
    """当前用户的工作台目录，不存在时建出来（CLI 需要一个存在的 cwd）。``user_id`` 非法时抛 ``ValueError``。"""
    path = layout.user_workspace_dir(user_id)
    if not path.is_dir():
        path.mkdir(parents=True, exist_ok=True)
    return path


__all__ = [
    "WORKSPACE_SCOPE",
    "WORKSPACE_USAGE_PROJECT",
    "SessionKind",
    "ensure_workspace_dir",
    "is_workspace_scope",
    "session_kind",
    "usage_project_name",
]
