"""把成员权限（``lib.access.project_access``）接到服务端各入口：REST 依赖、协作、Agent 与远程 MCP 共用。

**无权限一律 404**（``project_not_found``，与项目不存在同形），不暴露项目是否存在；已能检视但要写入时回
**403**（``project_edit_forbidden``）——这时成员本来就看得到项目，403 不泄露额外信息，还能告诉前端停用编辑的原因。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from typing import Any

from starlette.requests import HTTPConnection

from lib.access.project_access import (
    FULL_ACCESS,
    NO_ACCESS,
    ProjectAccess,
    ProjectPermission,
    grant_project_creator,
    load_project_access,
    load_series_permissions,
    permission_satisfies,
    single_project_access,
)
from lib.db import async_session_factory
from lib.db.models.user import FULL_PROJECT_ACCESS_ROLES
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.infra.api_errors import ApiError, NotFoundError
from server.auth import EMBEDDED_AGENT_SUB, CurrentUser, CurrentUserInfo

_READ_ONLY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: 端点函数上的标记：写法是 POST 等，语义却只读（签发下载令牌、预览、估价），``view`` 即可调用。
_VIEWER_ALLOWED_ATTR = "__project_viewers_allowed__"


def allow_project_viewers[F: Callable[..., Any]](endpoint: F) -> F:
    """标记一个非 GET 端点只读取项目、不改动项目，``view`` 权限即可调用。"""
    setattr(endpoint, _VIEWER_ALLOWED_ATTR, True)
    return endpoint


#: 正在驱动项目 Agent 的账号：会话路由在发送、改写消息前设定，开始会话时据此签发内嵌 Agent 的令牌、
#: 把 Agent 新建项目的建立者授权记在这位账号名下。只在开始会话的那次请求里有效。
_agent_driver: ContextVar[str | None] = ContextVar("agent_driver", default=None)


def set_agent_driver(user_id: str) -> None:
    _agent_driver.set(user_id)


def current_agent_driver() -> str | None:
    return _agent_driver.get()


async def access_of(user: CurrentUserInfo) -> ProjectAccess:
    """这位调用者看得到哪些项目、能改哪些项目。

    内嵌 Agent 的令牌带着会话所属项目时，访问范围只剩这一个项目，且不超过会话主人本身的权限。
    """
    if user.sub == EMBEDDED_AGENT_SUB:
        # 内嵌 Agent 的令牌只代表会话项目的编辑者，不查任何账号的授权（见 server.auth._embedded_agent_user）
        return single_project_access(user.agent_project) if user.agent_project else NO_ACCESS
    if user.role in FULL_PROJECT_ACCESS_ROLES:
        access = FULL_ACCESS
    else:
        async with async_session_factory() as session:
            access = await load_project_access(session, user_id=user.id, role=user.role)
    if user.agent_project is not None:
        permission = access.permission(user.agent_project)
        if permission is None:
            return NO_ACCESS
        return ProjectAccess(unrestricted=False, permissions={user.agent_project: permission})
    return access


async def project_permission(user: CurrentUserInfo, project_name: str) -> ProjectPermission | None:
    return (await access_of(user)).permission(project_name)


async def ensure_project_permission(
    user: CurrentUserInfo, project_name: str, required: ProjectPermission
) -> ProjectPermission:
    """没有权限时抛出：看不到 → 404 ``project_not_found``；只能看却要写 → 403 ``project_edit_forbidden``。"""
    granted = await project_permission(user, project_name)
    if granted is None:
        raise NotFoundError("project_not_found", name=project_name)
    if not permission_satisfies(granted, required):
        raise ApiError("project_edit_forbidden", status_code=403, name=project_name)
    return granted


async def visible_project_names(user: CurrentUserInfo, project_names: Iterable[str]) -> list[str]:
    """按原顺序保留调用者看得到的项目名。列表、统计、历史等按项目汇总的入口都经这里过滤。"""
    return (await access_of(user)).visible(project_names)


async def visible_project_filter(user: CurrentUserInfo) -> frozenset[str] | None:
    """按项目汇总的查询（任务、用量、回收区）要加的项目过滤：``None`` 表示不受限，否则只查这些项目。"""
    access = await access_of(user)
    if access.unrestricted:
        return None
    return frozenset(access.permissions)


async def series_permission(user: CurrentUserInfo, series_id: int) -> ProjectPermission | None:
    """对系列本身（设定、项目归属、共用资产）的权限：``admin`` 与 ``editor_all`` 一律 edit，``member`` 取系列授权。"""
    if is_full_access(user):
        return "edit"
    if user.agent_project is not None:
        return None
    async with async_session_factory() as session:
        return (await load_series_permissions(session, user_id=user.id)).get(series_id)


async def ensure_series_edit(user: CurrentUserInfo) -> None:
    """建立、删除系列只给不受项目授权限制的角色。"""
    if not is_full_access(user):
        raise ApiError("shared_content_editor_only", status_code=403)


def required_permission(connection: HTTPConnection) -> ProjectPermission:
    """路由要求的权限：读取类（GET / HEAD / OPTIONS、WebSocket、标了 :func:`allow_project_viewers`）要 ``view``，其余要 ``edit``。"""
    if connection.scope.get("type") == "websocket":
        return "view"
    if connection.scope.get("method", "GET") in _READ_ONLY_METHODS:
        return "view"
    endpoint = getattr(connection.scope.get("route"), "endpoint", None)
    if getattr(endpoint, _VIEWER_ALLOWED_ATTR, False):
        return "view"
    return "edit"


async def require_project_access(connection: HTTPConnection, user: CurrentUser) -> None:
    """统一的项目权限依赖，挂在 ``server/app.py`` 每个需要登录的 router 上。

    路由没有项目路径参数时直接放行（路径参数的判定与 ``require_valid_project_name`` 同一份）；
    有时按 :func:`required_permission` 检查。``tests/integration/server/test_project_access_enforcement.py``
    枚举全部带项目路径参数的路由，确认每一条都挂了它。
    """
    from server.dependencies import project_name_param

    name = project_name_param(connection)
    if name is None:
        # 限定在项目里的身份（内嵌 Agent 的令牌）默认碰不到项目之外的任何接口：账号、密钥、成员管理、全局设定一律拒绝，
        # 只放行 AGENT_UNSCOPED_ALLOWLIST 里 Agent 确实要用的只读接口
        if user.agent_project is not None and not _agent_may_reach(connection):
            raise ApiError("agent_route_forbidden", status_code=403)
        return
    await ensure_project_permission(user, name, required_permission(connection))


#: 内嵌 Agent 的令牌在项目之外能碰到的接口（方法, 路由模板）。只收只读、不涉及账号与凭据的接口：
#: 「适配自定义调用端点」技能读端点清单与定义、校验草稿；保存与试跑属于全局设定的写入，Agent 一律不能做。
AGENT_UNSCOPED_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api/v1/custom-endpoints"),
        ("GET", "/api/v1/custom-endpoints/{endpoint_id}"),
        ("GET", "/api/v1/custom-providers/endpoints"),
        ("GET", "/api/v1/custom-providers/endpoints/{endpoint_key}/definition"),
        ("POST", "/api/v1/custom-endpoints/validate"),
        ("POST", "/api/v1/custom-endpoints/check-response"),
    }
)


_AGENT_UNSCOPED_PATTERNS = tuple(
    (method, re.compile("^" + re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template)) + "$"))
    for method, template in sorted(AGENT_UNSCOPED_ALLOWLIST)
)


def _agent_may_reach(connection: HTTPConnection) -> bool:
    """按请求的实际路径匹配放行清单（嵌套挂载的路由模板不带完整前缀，不能拿模板比）。"""
    method = connection.scope.get("method", "GET")
    path = connection.scope.get("path", "")
    return any(method == allowed and pattern.fullmatch(path) for allowed, pattern in _AGENT_UNSCOPED_PATTERNS)


def is_full_access(user: CurrentUserInfo) -> bool:
    """不受项目授权限制（``admin``、``editor_all``，或关闭认证时的匿名管理员）；内嵌 Agent 仍限于会话项目。"""
    return user.role in FULL_PROJECT_ACCESS_ROLES and user.agent_project is None


async def grant_creator(user: CurrentUserInfo, project_name: str) -> None:
    """Web 端建立（含导入）项目时，建立者获得 ``edit``。"""
    await grant_project_creator(async_session_factory, user_id=user.id, project_name=project_name)


async def forget_project_grants(project_name: str) -> None:
    """项目永久删除后清掉授权，免得之后同名的新项目沿用旧授权。"""
    async with async_session_factory() as session, session.begin():
        await ProjectGrantRepository(session).delete_project_grants(project_name)


__all__ = [
    "access_of",
    "allow_project_viewers",
    "current_agent_driver",
    "ensure_project_permission",
    "ensure_series_edit",
    "forget_project_grants",
    "grant_creator",
    "is_full_access",
    "project_permission",
    "require_project_access",
    "required_permission",
    "series_permission",
    "set_agent_driver",
    "visible_project_filter",
    "visible_project_names",
]
