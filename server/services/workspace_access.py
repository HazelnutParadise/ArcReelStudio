"""全局资源按角色限制写入（Spec #43「全局资源」）。

| 资源 | ``admin`` | ``editor_all`` | ``member`` |
|---|---|---|---|
| 供应商、API Key、订阅连线、Agent 设定、模型目录、计价倍率、成员管理 | 可改 | 只能用 | 只能用 |
| 提示模板、共用素材库 | 可改 | 可改 | 只能用 |

两个依赖挂在 ``server/app.py`` 的 router 注册处：读取（GET / HEAD / OPTIONS）人人可用，其余方法按角色放行。
内嵌 Agent 的令牌限定在会话项目，一律当作没有这些权限。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from starlette.requests import HTTPConnection

from lib.db.models.user import FULL_PROJECT_ACCESS_ROLES
from lib.infra.api_errors import ApiError
from server.auth import CurrentUser, CurrentUserInfo

_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: 端点函数上的标记：写法是 POST 等，却只是「使用」共用内容（例如把共用素材套用到自己能编辑的项目），
#: 不改动共用内容本身；端点自行检查目标项目的权限。
_MEMBER_USE_ATTR = "__workspace_member_use__"


def member_use[F: Callable[..., Any]](endpoint: F) -> F:
    """标记一个写入方法的端点只使用共用内容、不改它，所有角色都能调用（项目权限由端点自己检查）。"""
    setattr(endpoint, _MEMBER_USE_ATTR, True)
    return endpoint


def _is_read(connection: HTTPConnection) -> bool:
    if connection.scope.get("method", "GET") in _READ_ONLY_METHODS:
        return True
    endpoint = getattr(connection.scope.get("route"), "endpoint", None)
    return bool(getattr(endpoint, _MEMBER_USE_ATTR, False))


def can_change_workspace_settings(user: CurrentUserInfo) -> bool:
    # 限定在项目里的身份（内嵌 Agent）一律不算管理员
    return user.role == "admin" and user.agent_project is None


def can_change_shared_content(user: CurrentUserInfo) -> bool:
    return user.role in FULL_PROJECT_ACCESS_ROLES and user.agent_project is None


async def require_admin_for_writes(connection: HTTPConnection, user: CurrentUser) -> None:
    """供应商、订阅连线、Agent 设定、模型目录、计价倍率等全局设定：只有 ``admin`` 可改。"""
    if not _is_read(connection) and not can_change_workspace_settings(user):
        raise ApiError("workspace_setting_admin_only", status_code=403)


async def require_shared_editor_for_writes(connection: HTTPConnection, user: CurrentUser) -> None:
    """提示模板、共用素材库等创作内容：``admin`` 与 ``editor_all`` 可改。"""
    if not _is_read(connection) and not can_change_shared_content(user):
        raise ApiError("shared_content_editor_only", status_code=403)


__all__ = [
    "can_change_shared_content",
    "can_change_workspace_settings",
    "member_use",
    "require_admin_for_writes",
    "require_shared_editor_for_writes",
]
