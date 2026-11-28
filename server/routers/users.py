"""成员管理 API：列出、新增成员，修改角色、启用状态或重设密码，设定成员对项目与系列的授权。只允许管理员本人以网页登录调用。"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from lib.access.project_access import as_permission
from lib.db import async_session_factory
from lib.db.models.user import User
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.series_repo import SeriesRepository
from lib.db.repositories.user_repo import UserRepository
from lib.infra.api_errors import NotFoundError
from lib.infra.data_root_layout import DataRootLayout
from lib.project.project_manager import get_project_manager
from server.auth import AdminUser
from server.services import accounts

router = APIRouter()


class UserInfo(BaseModel):
    id: str
    username: str
    role: str
    is_active: bool
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> UserInfo:
        return cls(
            id=user.id,
            username=user.username,
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
        )


WorkspaceRole = Literal["admin", "editor_all", "member"]


class CreateUserRequest(BaseModel):
    username: str
    password: str
    # 新成员默认只能使用被授权的项目（Spec #43）
    role: WorkspaceRole = "member"


class UpdateUserRequest(BaseModel):
    role: WorkspaceRole | None = None
    is_active: bool | None = None
    # 管理员替成员重设的新密码
    password: str | None = None


@router.get("/users", response_model=list[UserInfo])
async def list_users(_admin: AdminUser) -> list[UserInfo]:
    async with async_session_factory() as session:
        return [UserInfo.of(user) for user in await accounts.list_accounts(session)]


@router.post("/users", response_model=UserInfo, status_code=201)
async def create_user(body: CreateUserRequest, _admin: AdminUser) -> UserInfo:
    async with async_session_factory() as session, session.begin():
        user = await accounts.create_account(session, username=body.username, password=body.password, role=body.role)
        return UserInfo.of(user)


@router.patch("/users/{user_id}", response_model=UserInfo)
async def update_user(user_id: str, body: UpdateUserRequest, admin: AdminUser) -> UserInfo:
    async with async_session_factory() as session, session.begin():
        user = await accounts.update_account(
            session,
            actor_id=admin.id,
            user_id=user_id,
            role=body.role,
            is_active=body.is_active,
            password=body.password,
            initial_password_path=DataRootLayout.current().initial_admin_password_path,
        )
        return UserInfo.of(user)


# --- 项目与系列授权（Spec #43）。只对 member 生效；admin 与 editor_all 本来就能编辑全部项目。---------------

ProjectPermissionValue = Literal["view", "edit"]


class ProjectGrantInfo(BaseModel):
    project_name: str
    permission: ProjectPermissionValue


class SeriesGrantInfo(BaseModel):
    series_id: int
    permission: ProjectPermissionValue


class UserGrants(BaseModel):
    projects: list[ProjectGrantInfo]
    series: list[SeriesGrantInfo]


class SetGrantRequest(BaseModel):
    permission: ProjectPermissionValue


class ProjectMemberGrant(BaseModel):
    user_id: str
    username: str
    role: str
    #: 成员直接拿到的项目授权；没有时为空
    project_permission: ProjectPermissionValue | None
    #: 经项目所属系列继承的授权；没有时为空
    series_permission: ProjectPermissionValue | None


async def _require_user(session, user_id: str) -> User:
    user = await UserRepository(session).get(user_id)
    if user is None:
        raise NotFoundError("user_not_found", user_id=user_id)
    return user


def _grants_of(projects, series) -> UserGrants:
    return UserGrants(
        projects=[ProjectGrantInfo(project_name=g.project_name, permission=g.permission) for g in projects],
        series=[SeriesGrantInfo(series_id=g.series_id, permission=g.permission) for g in series],
    )


def _canonical_project_name(project_name: str) -> str | None:
    """授权以项目目录的实际名字存储。

    项目名只允许英文字母、数字与中划线（``ProjectManager.normalize_project_name``），没有 Unicode 组合形式的差异；
    但在不区分大小写的文件系统上 ``Demo`` 与 ``demo`` 指向同一个目录。权限判断按原文比对（不放宽大小写，免得在
    区分大小写的系统上把授权套到另一个项目），所以存储时就要落成目录的实际名字，之后的请求与列表才对得上。
    """
    manager = get_project_manager()
    if not manager.project_exists(project_name):
        return None
    names = manager.list_projects()
    if project_name in names:
        return project_name
    folded = [name for name in names if name.casefold() == project_name.casefold()]
    return folded[0] if len(folded) == 1 else None


@router.get("/users/{user_id}/grants", response_model=UserGrants)
async def get_user_grants(user_id: str, _admin: AdminUser) -> UserGrants:
    async with async_session_factory() as session:
        await _require_user(session, user_id)
        repo = ProjectGrantRepository(session)
        return _grants_of(await repo.project_grants_of_user(user_id), await repo.series_grants_of_user(user_id))


@router.put("/users/{user_id}/grants/projects/{project_name}", response_model=UserGrants)
async def set_project_grant(user_id: str, project_name: str, body: SetGrantRequest, _admin: AdminUser) -> UserGrants:
    canonical = await asyncio.to_thread(_canonical_project_name, project_name)
    if canonical is None:
        raise NotFoundError("grant_target_not_found")
    async with async_session_factory() as session, session.begin():
        await _require_user(session, user_id)
        repo = ProjectGrantRepository(session)
        await repo.set_project_grant(user_id=user_id, project_name=canonical, permission=body.permission)
        return _grants_of(await repo.project_grants_of_user(user_id), await repo.series_grants_of_user(user_id))


@router.delete("/users/{user_id}/grants/projects/{project_name}", response_model=UserGrants)
async def remove_project_grant(user_id: str, project_name: str, _admin: AdminUser) -> UserGrants:
    async with async_session_factory() as session, session.begin():
        await _require_user(session, user_id)
        repo = ProjectGrantRepository(session)
        await repo.remove_project_grant(user_id=user_id, project_name=project_name)
        return _grants_of(await repo.project_grants_of_user(user_id), await repo.series_grants_of_user(user_id))


@router.put("/users/{user_id}/grants/series/{series_id}", response_model=UserGrants)
async def set_series_grant(user_id: str, series_id: int, body: SetGrantRequest, _admin: AdminUser) -> UserGrants:
    async with async_session_factory() as session, session.begin():
        await _require_user(session, user_id)
        if await SeriesRepository(session).get(series_id) is None:
            raise NotFoundError("grant_target_not_found")
        repo = ProjectGrantRepository(session)
        await repo.set_series_grant(user_id=user_id, series_id=series_id, permission=body.permission)
        return _grants_of(await repo.project_grants_of_user(user_id), await repo.series_grants_of_user(user_id))


@router.delete("/users/{user_id}/grants/series/{series_id}", response_model=UserGrants)
async def remove_series_grant(user_id: str, series_id: int, _admin: AdminUser) -> UserGrants:
    async with async_session_factory() as session, session.begin():
        await _require_user(session, user_id)
        repo = ProjectGrantRepository(session)
        await repo.remove_series_grant(user_id=user_id, series_id=series_id)
        return _grants_of(await repo.project_grants_of_user(user_id), await repo.series_grants_of_user(user_id))


@router.get("/projects/{project_name}/members", response_model=list[ProjectMemberGrant])
async def list_project_members(project_name: str, _admin: AdminUser) -> list[ProjectMemberGrant]:
    """这个项目开放给哪些 member：直接授权与经系列继承的授权。admin 与 editor_all 不列，他们本来就能编辑。"""
    async with async_session_factory() as session:
        repo = ProjectGrantRepository(session)
        direct = {g.user_id: g.permission for g in await repo.grants_of_project(project_name)}
        series = await SeriesRepository(session).series_of_project(project_name)
        inherited = {g.user_id: g.permission for g in await repo.grants_of_series(series.id)} if series else {}
        members = [user for user in await accounts.list_accounts(session) if user.role == "member"]
    return [
        ProjectMemberGrant(
            user_id=user.id,
            username=user.username,
            role=user.role,
            project_permission=as_permission(direct.get(user.id)),
            series_permission=as_permission(inherited.get(user.id)),
        )
        for user in members
        if user.id in direct or user.id in inherited
    ]
