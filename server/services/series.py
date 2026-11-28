"""系列的读写（docs/adr/0129）：系列 REST 端点与工作台 Agent 的系列工具共用这一份逻辑。

失败以本模块的异常表达，调用方各自映射成 HTTP 错误或工具 problem。项目是否存在一律按
:func:`server.services.project.project_directory.listed_project_names` 判定。

成员权限（Spec #43）在这里检查一次，端点与工具都经过：系列里只列出 ``actor`` 看得到的项目；改系列（设定、项目归属、
共用资产）要求对系列有 edit（不受项目授权限制的角色，或系列授权为 edit 的成员）；建立与删除系列只给不受项目授权
限制的角色；把项目放进或移出系列另要求对这个项目有 edit。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lib.access.project_access import ProjectAccess, load_series_permissions
from lib.db.models.series import Series
from lib.db.repositories.asset_repo import AssetRepository
from lib.db.repositories.project_grant_repo import ProjectGrantRepository
from lib.db.repositories.series_repo import SeriesRepository
from lib.project.project_manager import ProjectManager
from server.services.project.project_directory import listed_project_names


class SeriesView(BaseModel):
    id: int
    name: str
    description: str
    world_setting: str
    plot_setting: str
    #: 属于这个系列、且目前存在的项目（项目 ID）
    project_names: list[str]
    #: 这个系列共用的全局资产库条目 id
    asset_ids: list[str]
    updated_at: str | None


class SeriesError(Exception):
    """系列操作失败的基类。"""


class SeriesNotFoundError(SeriesError):
    def __init__(self, series_id: int) -> None:
        super().__init__(f"series not found: {series_id}")
        self.series_id = series_id


class SeriesNameRequiredError(SeriesError):
    pass


class SeriesNameConflictError(SeriesError):
    def __init__(self, name: str) -> None:
        super().__init__(f"series name already exists: {name}")
        self.name = name


class SeriesProjectNotFoundError(SeriesError):
    def __init__(self, project_name: str) -> None:
        super().__init__(f"project not found: {project_name}")
        self.project_name = project_name


class SeriesAssetNotFoundError(SeriesError):
    pass


class SeriesForbiddenError(SeriesError):
    """对系列没有 edit，或要建立、删除系列却不是不受项目授权限制的角色。"""


class SeriesProjectEditForbiddenError(SeriesError):
    """看得到项目、但没有 edit，不能把它放进或移出系列。"""

    def __init__(self, project_name: str) -> None:
        super().__init__(f"project edit forbidden: {project_name}")
        self.project_name = project_name


@dataclass(frozen=True)
class SeriesActor:
    """操作系列的人：对项目的访问范围，以及读系列授权用的账号（``None`` 表示没有系列授权，如项目 Agent 的令牌）。"""

    access: ProjectAccess
    account_id: str | None


async def _visible(actor: SeriesActor, projects: ProjectManager) -> set[str]:
    return set(actor.access.visible(await listed_project_names(projects)))


async def _require_series_edit(session: AsyncSession, actor: SeriesActor, series_id: int) -> None:
    if actor.access.unrestricted:
        return
    if (
        actor.account_id is not None
        and (await load_series_permissions(session, user_id=actor.account_id)).get(series_id) == "edit"
    ):
        return
    raise SeriesForbiddenError()


def _require_full_access(actor: SeriesActor) -> None:
    if not actor.access.unrestricted:
        raise SeriesForbiddenError()


def _require_project_edit(actor: SeriesActor, project_name: str, visible: set[str]) -> None:
    if project_name not in visible:
        raise SeriesProjectNotFoundError(project_name)
    if not actor.access.can_edit(project_name):
        raise SeriesProjectEditForbiddenError(project_name)


async def _view(repo: SeriesRepository, series: Series, existing: set[str]) -> SeriesView:
    return SeriesView(
        id=series.id,
        name=series.name,
        description=series.description,
        world_setting=series.world_setting,
        plot_setting=series.plot_setting,
        project_names=[name for name in await repo.project_names(series.id) if name in existing],
        asset_ids=await repo.asset_ids(series.id),
        updated_at=series.updated_at.isoformat() if series.updated_at else None,
    )


async def _require(repo: SeriesRepository, series_id: int) -> Series:
    series = await repo.get(series_id)
    if series is None:
        raise SeriesNotFoundError(series_id)
    return series


def _clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise SeriesNameRequiredError()
    return cleaned


def ensure_can_delete_series(actor: SeriesActor) -> None:
    """删除系列的权限，供需要先问用户确认的调用方在确认之前检查。"""
    _require_full_access(actor)


async def ensure_can_change_membership(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, project_name: str
) -> None:
    """把项目放进或移出系列的权限（系列 edit 加项目 edit），供需要先问用户确认的调用方在确认之前检查。"""
    repo = SeriesRepository(session)
    await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    _require_project_edit(actor, project_name, await _visible(actor, projects))


async def list_series(session: AsyncSession, projects: ProjectManager, actor: SeriesActor) -> list[SeriesView]:
    repo = SeriesRepository(session)
    existing = await _visible(actor, projects)
    return [await _view(repo, series, existing) for series in await repo.list()]


async def get_series(session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int) -> SeriesView:
    repo = SeriesRepository(session)
    return await _view(repo, await _require(repo, series_id), await _visible(actor, projects))


async def create_series(session: AsyncSession, actor: SeriesActor, *, name: str, description: str = "") -> SeriesView:
    _require_full_access(actor)
    repo = SeriesRepository(session)
    cleaned = _clean_name(name)
    if await repo.get_by_name(cleaned) is not None:
        raise SeriesNameConflictError(cleaned)
    try:
        series = await repo.create(name=cleaned, description=description.strip())
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise SeriesNameConflictError(cleaned) from exc
    return await _view(repo, series, set())


async def update_series(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, fields: dict[str, Any]
) -> SeriesView:
    """只改 ``fields`` 里给出的字段（name、description、world_setting、plot_setting）。"""
    repo = SeriesRepository(session)
    series = await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    fields = dict(fields)
    if "name" in fields:
        fields["name"] = _clean_name(fields["name"])
        other = await repo.get_by_name(fields["name"])
        if other is not None and other.id != series.id:
            raise SeriesNameConflictError(fields["name"])
    try:
        await repo.update(series, **fields)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise SeriesNameConflictError(fields.get("name", "")) from exc
    return await _view(repo, series, await _visible(actor, projects))


async def delete_series(session: AsyncSession, actor: SeriesActor, series_id: int) -> None:
    """删除系列：它的项目回到不属于任何系列，项目本身与资产库里的资产都不受影响；系列授权一并删除。"""
    _require_full_access(actor)
    repo = SeriesRepository(session)
    await _require(repo, series_id)
    await ProjectGrantRepository(session).delete_series_grants(series_id)
    await repo.delete(series_id)
    await session.commit()


async def add_project(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, project_name: str
) -> SeriesView:
    """把项目放进这个系列。一个项目至多属于一个系列：它原本在别的系列时改到这里。

    要求对系列与项目都有 edit：放进系列等于把项目开放给系列的授权对象。
    """
    repo = SeriesRepository(session)
    series = await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    existing = await _visible(actor, projects)
    _require_project_edit(actor, project_name, existing)
    await repo.set_project(series_id, project_name)
    await session.commit()
    return await _view(repo, series, existing)


async def remove_project(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, project_name: str
) -> SeriesView:
    repo = SeriesRepository(session)
    series = await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    existing = await _visible(actor, projects)
    _require_project_edit(actor, project_name, existing)
    await repo.remove_project(series_id, project_name)
    await session.commit()
    return await _view(repo, series, existing)


async def add_asset(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, asset_id: str
) -> SeriesView:
    repo = SeriesRepository(session)
    series = await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    if await AssetRepository(session).get_by_id(asset_id) is None:
        raise SeriesAssetNotFoundError()
    await repo.add_asset(series_id, asset_id)
    await session.commit()
    return await _view(repo, series, await _visible(actor, projects))


async def remove_asset(
    session: AsyncSession, projects: ProjectManager, actor: SeriesActor, series_id: int, asset_id: str
) -> SeriesView:
    repo = SeriesRepository(session)
    series = await _require(repo, series_id)
    await _require_series_edit(session, actor, series_id)
    await repo.remove_asset(series_id, asset_id)
    await session.commit()
    return await _view(repo, series, await _visible(actor, projects))


__all__ = [
    "SeriesActor",
    "SeriesAssetNotFoundError",
    "SeriesError",
    "SeriesForbiddenError",
    "SeriesNameConflictError",
    "SeriesNameRequiredError",
    "SeriesNotFoundError",
    "SeriesProjectEditForbiddenError",
    "SeriesProjectNotFoundError",
    "SeriesView",
    "add_asset",
    "add_project",
    "create_series",
    "delete_series",
    "ensure_can_change_membership",
    "ensure_can_delete_series",
    "get_series",
    "list_series",
    "remove_asset",
    "remove_project",
    "update_series",
]
