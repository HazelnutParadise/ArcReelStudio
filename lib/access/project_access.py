"""成员对项目的权限解析：所有入口（REST、SSE、协作、Agent、远程 MCP）共用这一处判断。

规则（Spec #43「决策」）：

- 角色优先：``admin`` 与 ``editor_all`` 对所有项目都是 ``edit``。
- ``member`` 取项目授权与项目所属系列授权中较高的一个；没有任何授权即看不到项目。
- 系列授权随项目的系列归属变化：移出系列后不再继承，加入系列后立刻继承。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lib.db.models.project_grant import PROJECT_PERMISSIONS, ProjectGrant, SeriesGrant
from lib.db.models.series import SeriesProject
from lib.db.models.user import FULL_PROJECT_ACCESS_ROLES, User
from lib.db.repositories.project_grant_repo import ProjectGrantRepository

ProjectPermission = Literal["view", "edit"]

_RANK = {permission: rank for rank, permission in enumerate(PROJECT_PERMISSIONS)}


def as_permission(value: object) -> ProjectPermission | None:
    """把数据库里读出的字符串收窄成权限值；不认识的值视为没有授权。"""
    if value == "view":
        return "view"
    if value == "edit":
        return "edit"
    return None


def higher_permission(a: ProjectPermission | None, b: ProjectPermission | None) -> ProjectPermission | None:
    """两个来源里较高的权限；``None`` 表示该来源没有授权。"""
    if a is None:
        return b
    if b is None:
        return a
    return a if _RANK[a] >= _RANK[b] else b


def permission_satisfies(granted: ProjectPermission | None, required: ProjectPermission) -> bool:
    """``granted`` 是否足以执行要求 ``required`` 的操作（``edit`` 包含 ``view``）。"""
    return granted is not None and _RANK[granted] >= _RANK[required]


def resolve_project_permission(
    *,
    role: str,
    project_name: str,
    project_grants: Mapping[str, ProjectPermission],
    series_grants: Mapping[int, ProjectPermission],
    project_series: Mapping[str, int],
) -> ProjectPermission | None:
    """纯函数：给定角色、成员的授权与项目所属系列，回传 ``edit`` / ``view`` / ``None``。"""
    if role in FULL_PROJECT_ACCESS_ROLES:
        return "edit"
    series_id = project_series.get(project_name)
    inherited = series_grants.get(series_id) if series_id is not None else None
    return higher_permission(project_grants.get(project_name), inherited)


@dataclass(frozen=True)
class ProjectAccess:
    """一位账号对工作区项目的访问范围。

    ``unrestricted`` 为真时（``admin``、``editor_all``）所有项目都是 ``edit``；否则只有 ``permissions`` 里列出的项目可见。
    """

    unrestricted: bool
    permissions: Mapping[str, ProjectPermission] = field(default_factory=dict)

    def permission(self, project_name: str) -> ProjectPermission | None:
        if self.unrestricted:
            return "edit"
        return self.permissions.get(project_name)

    def can_view(self, project_name: str) -> bool:
        return self.permission(project_name) is not None

    def can_edit(self, project_name: str) -> bool:
        return self.permission(project_name) == "edit"

    def visible(self, project_names: Iterable[str]) -> list[str]:
        """按原顺序保留看得到的项目名。"""
        return [name for name in project_names if self.can_view(name)]


#: 对所有项目都有编辑权限的访问范围。
FULL_ACCESS = ProjectAccess(unrestricted=True)
#: 看不到任何项目的访问范围。
NO_ACCESS = ProjectAccess(unrestricted=False)


def single_project_access(project_name: str, permission: ProjectPermission = "edit") -> ProjectAccess:
    """只看得到一个项目的访问范围：项目 Agent 会话限定在会话所属项目，``list_projects`` 也只列出它。"""
    return ProjectAccess(unrestricted=False, permissions={project_name: permission})


async def load_project_access(session: AsyncSession, *, user_id: str, role: str) -> ProjectAccess:
    """读出账号的全部授权，解析成访问范围；``member`` 的结果只含有授权的项目。"""
    if role in FULL_PROJECT_ACCESS_ROLES:
        return FULL_ACCESS
    project_rows = await session.execute(
        select(ProjectGrant.project_name, ProjectGrant.permission).where(ProjectGrant.user_id == user_id)
    )
    permissions: dict[str, ProjectPermission] = {
        name: granted for name, permission in project_rows.all() if (granted := as_permission(permission)) is not None
    }
    inherited_rows = await session.execute(
        select(SeriesProject.project_name, SeriesGrant.permission)
        .join(SeriesGrant, SeriesGrant.series_id == SeriesProject.series_id)
        .where(SeriesGrant.user_id == user_id)
    )
    for name, permission in inherited_rows.all():
        if (granted := as_permission(permission)) is not None:
            permissions[name] = higher_permission(permissions.get(name), granted) or granted
    return ProjectAccess(unrestricted=False, permissions=permissions)


async def load_account_access(sessions: async_sessionmaker[AsyncSession], user_id: str | None) -> ProjectAccess:
    """按账号 id 读出角色与授权；账号不存在或已停用时看不到任何项目。不经 HTTP 认证的入口（远程 MCP）用它。"""
    if user_id is None:
        return NO_ACCESS
    async with sessions() as session:
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            return NO_ACCESS
        return await load_project_access(session, user_id=user.id, role=user.role)


async def load_series_permissions(session: AsyncSession, *, user_id: str) -> dict[int, ProjectPermission]:
    """账号直接拿到的系列授权（不含经由项目授权推出的可见性）。"""
    rows = await session.execute(
        select(SeriesGrant.series_id, SeriesGrant.permission).where(SeriesGrant.user_id == user_id)
    )
    return {
        series_id: granted for series_id, permission in rows.all() if (granted := as_permission(permission)) is not None
    }


async def grant_project_creator(sessions: async_sessionmaker[AsyncSession], *, user_id: str, project_name: str) -> None:
    """新项目的建立者获得 ``edit``（Spec #43「新项目默认」）。

    ``admin`` 与 ``editor_all`` 本来就能编辑，照样记一条：之后被降为 ``member`` 也保有自己建的项目。
    账号不存在（如测试里的占位账号）时不记。
    """
    async with sessions() as session, session.begin():
        if await session.get(User, user_id) is None:
            return
        await ProjectGrantRepository(session).set_project_grant(
            user_id=user_id, project_name=project_name, permission="edit"
        )


__all__ = [
    "FULL_ACCESS",
    "NO_ACCESS",
    "ProjectAccess",
    "ProjectPermission",
    "as_permission",
    "grant_project_creator",
    "higher_permission",
    "load_account_access",
    "load_project_access",
    "load_series_permissions",
    "permission_satisfies",
    "resolve_project_permission",
    "single_project_access",
]
