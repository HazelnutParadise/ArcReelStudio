"""Agent 工具箱的用量与清空：项目工具箱与当前用户的工作台工具箱两组对称端点。

工具箱是 Agent 自己写的程序与装的依赖（见 ``lib.agent.agent_toolbox``）。两组端点形状一致，只在会话目录
从哪里派生：项目工具箱来自项目目录，工作台工具箱来自当前用户的工作台目录（URL 不带 user_id）。

拆成两个 APIRouter：项目端点要挂 ``require_project_migration_ok``，该依赖从 ``project_name`` 路径参数取项目，
挂到不带该参数的用户端点上会直接抛 RuntimeError。项目端点的 ``view`` / ``edit`` 由 ``require_project_access``
按方法放行：GET 要 ``view``，DELETE 要 ``edit``。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel

from lib.agent.agent_toolbox import ToolboxUsage, clear_agent_toolbox, toolbox_usage
from lib.infra.api_errors import ApiError, BadRequestError, NotFoundError
from lib.infra.async_thread import run_sync_transaction
from lib.project.project_manager import get_project_manager
from server.auth import CurrentUser, CurrentUserInfo

logger = logging.getLogger(__name__)

user_router = APIRouter(prefix="/agent/toolbox")
project_router = APIRouter(prefix="/projects/{project_name}/agent-toolbox")


class ToolboxUsageResponse(BaseModel):
    bytes: int
    files: int


def _project_session_dir(project_name: str) -> Path:
    manager = get_project_manager()
    try:
        return manager.get_project_path(project_name)
    except ValueError as exc:
        raise BadRequestError("invalid_project_name", name=project_name) from exc
    except FileNotFoundError as exc:
        raise NotFoundError("project_not_found", name=project_name) from exc


def _workspace_session_dir(user: CurrentUserInfo) -> Path:
    return get_project_manager().layout.user_workspace_dir(user.id)


def _usage(session_dir: Path) -> ToolboxUsageResponse:
    usage: ToolboxUsage = toolbox_usage(session_dir)
    return ToolboxUsageResponse(bytes=usage.bytes, files=usage.files)


def _clear(session_dir: Path) -> ToolboxUsageResponse:
    try:
        clear_agent_toolbox(session_dir)
    except OSError as exc:
        # 删不干净的旧内容已在工具箱外的隐藏目录里，这里失败多半是磁盘或权限问题：记下原因，回可翻译的错误
        logger.warning("清空工具箱失败: %s", session_dir, exc_info=True)
        raise ApiError("toolbox_clear_failed", status_code=500) from exc
    return _usage(session_dir)


async def _run(resolve_dir: Callable[[], Path], action: Callable[[Path], ToolboxUsageResponse]) -> ToolboxUsageResponse:
    """在线程里解析会话目录并完成磁盘操作：遍历与删除工具箱都是阻塞 I/O。"""
    return await run_sync_transaction(lambda: action(resolve_dir()))


@user_router.get("", response_model=ToolboxUsageResponse)
async def get_user_toolbox_usage(user: CurrentUser):
    """当前用户工作台工具箱的占用。"""
    return await _run(lambda: _workspace_session_dir(user), _usage)


@user_router.delete("", response_model=ToolboxUsageResponse)
async def clear_user_toolbox(user: CurrentUser):
    """清空当前用户的工作台工具箱，返回清空后的占用。"""
    return await _run(lambda: _workspace_session_dir(user), _clear)


@project_router.get("", response_model=ToolboxUsageResponse)
async def get_project_toolbox_usage(project_name: str):
    """项目工具箱的占用。"""
    return await _run(lambda: _project_session_dir(project_name), _usage)


@project_router.delete("", response_model=ToolboxUsageResponse)
async def clear_project_toolbox(project_name: str):
    """清空项目工具箱，返回清空后的占用。"""
    return await _run(lambda: _project_session_dir(project_name), _clear)
